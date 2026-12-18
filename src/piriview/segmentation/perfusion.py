"""LUNG-03 cutoff classification on the MASK-01 copied anatomical grid.

Immutable owner snapshots only. The shared original-value sampler defines finite
coverage, interpolation and precision; display windowing never enters this path.
"""
from dataclasses import dataclass, replace
import json
from .perfusion_fraction import class_roles
from uuid import uuid4
import numpy as np
from piriview.core.cancellation import check_cancelled, cancellation_scope
from piriview.imaging.masked_volume import affine
from piriview.imaging.resampling import sample_points
from piriview.segmentation.models import LabelMap, SegmentLabel, SegmentAssociation
from piriview.segmentation.processing_memory import require_memory
from piriview.segmentation.service import label_point_indices

BATCH = 32768


@dataclass(frozen=True, eq=False)
class PerfusionInput:
    fusion_id: str
    background: object
    overlay: object
    mask: LabelMap
    label_values: tuple
    base_to_overlay: object
    stamp: tuple
    creator: object


def capture(imaging, segmentation, fusion_id):
    fusion = imaging.fusion_descriptor(fusion_id)
    if fusion is None:
        raise ValueError('Load a masked Fusion, then use Mask Volumes with an anatomical lung segmentation.')
    base, overlay = (imaging.loaded_dataset(i) for i in (fusion.base_dataset_id, fusion.overlay_dataset_id))
    if base is None or overlay is None:
        raise ValueError('Masked Fusion sources are unavailable. Reload the result.')
    records = [getattr(s,'masked_metadata',None) for s in (base,overlay)]
    if not all(r and r.get('format')=='PiriView masked volume' for r in records):
        raise ValueError('Use Mask Volumes with an anatomical lung segmentation first.')
    copies = [r.get('copied_segmentation',{}) for r in records]
    identity = copies[0].get('segmentation_id')
    if not identity or copies[1].get('segmentation_id') != identity:
        raise ValueError('The Fusion layers do not share verified MASK-01 anatomical provenance.')
    try:mask = segmentation.get(identity)
    except KeyError:raise ValueError('The copied anatomical segmentation is missing. Recreate the masked Fusion.') from None
    if (mask.target_dataset_id != base.dataset_id or mask.values.shape != base.shape
            or not np.allclose(mask.affine,affine(base),rtol=0,atol=1e-6)
            or not np.allclose(mask.affine,copies[0]['affine_lps'],rtol=0,atol=1e-6)):
        raise ValueError('The MASK-01 anatomical grid no longer matches the loaded background.')
    labels = tuple((l['value'],l['label_id']) for l in copies[0]['labels'])
    if (not labels or tuple((l['value'],l['label_id']) for l in copies[1]['labels']) != labels
            or not set(labels) <= {(l.value,l.label_id) for l in mask.labels_for(base.dataset_id)}
            or not set(labels) <= {(l.value,l.label_id) for l in mask.labels_for(overlay.dataset_id)}):
        raise ValueError('The applied anatomical labels are missing or have changed identity. Recreate Mask Volumes.')
    if not imaging.approved_fusion_pair(base.dataset_id,overlay.dataset_id):
        raise ValueError('The masked Fusion has no approved physical mapping.')
    transform = imaging.coordinate_transform(base.dataset_id,overlay.dataset_id)
    return PerfusionInput(fusion_id,base,overlay,mask,tuple(v for v,_ in labels),transform,
        (imaging.catalog_revision,imaging.alignment_revision,segmentation.revision),segmentation.new_attribution())


def values_at_centres(source, xyz):
    """The same native-grid numerical definition for range, preview and generation."""
    a=source.mask.affine
    points=xyz@a[:3,:3].T+a[:3,3]
    sampled=sample_points(source.overlay.volume,source.overlay.mpr_geometry,source.base_to_overlay.points(points))
    x,y,z=xyz.astype(np.intp).T
    eligible=(np.isin(source.mask.values[z,y,x],source.label_values)
              & np.isfinite(source.background.volume[z,y,x]) & np.isfinite(sampled))
    return sampled,eligible


def chunks(source):
    shape=source.mask.values.shape
    for start in range(0,source.mask.values.size,BATCH):
        check_cancelled()
        flat=np.arange(start,min(start+BATCH,source.mask.values.size))
        z,y,x=np.unravel_index(flat,shape)
        yield start,np.column_stack((x,y,z))


def intensity_range(source, cancel, progress=lambda *args:None):
    require_memory(BATCH*512,'Perfusion range sampling')
    low,high=float('inf'),float('-inf')
    with cancellation_scope(cancel.is_set):
        for start,xyz in chunks(source):
            values,valid=values_at_centres(source,xyz)
            if valid.any():
                low=min(low,float(values[valid].min()));high=max(high,float(values[valid].max()))
            progress((start+len(xyz))/source.mask.values.size,'Measuring eligible Overlay values…')
        check_cancelled()
    if low>high:raise ValueError('No finite Overlay samples fall inside the applied lung labels and valid coverage.')
    return low,high


def generate(source, cutoff, cancel, progress=lambda *args:None):
    if not np.isfinite(cutoff):raise ValueError('Choose a finite cutoff.')
    # One byte per output voxel plus immutable commit copy and bounded sampler work.
    require_memory(2*source.mask.values.size+BATCH*512,'Perfusion segmentation')
    output=np.zeros(source.mask.values.shape,np.uint8)
    count=0
    with cancellation_scope(cancel.is_set):
        for start,xyz in chunks(source):
            values,valid=values_at_centres(source,xyz)
            output.reshape(-1)[start:start+len(xyz)]=np.where(valid,np.where(values<=cutoff,1,2),0)
            count+=np.count_nonzero(valid)
            progress((start+len(xyz))/output.size,'Generating complementary perfusion labels…')
        check_cancelled()
        if not count:raise ValueError('No eligible lung voxels; no segmentation created.')
        result=LabelMap('seg:'+uuid4().hex,'','Lung perfusion',output,source.mask.affine,
            source.background.dataset_id,
            (SegmentLabel(1,'Perfusion defect',(220,60,70),origin='derived',created_by=source.creator),
             SegmentLabel(2,'Normal perfusion',(50,200,140),origin='derived',created_by=source.creator)),
            f'LUNG-03: Overlay <= {cutoff:.17g}; MASK-01 anatomy {source.mask.segmentation_id}; Fusion {source.fusion_id}',
            associations=tuple(SegmentAssociation(s.dataset_id) for s in (source.background,source.overlay)),
            created_by=source.creator)
        record = dict(kind="perfusion", fusion_id=source.fusion_id,
            background_id=source.background.dataset_id, overlay_id=source.overlay.dataset_id,
            anatomy_id=source.mask.segmentation_id, description=result.association,
            class_roles=class_roles(result.labels))
        result = replace(result, association="PiriView Lung result: " + json.dumps(record, sort_keys=True))
        check_cancelled()
    return result


def preview_slice(source, plane, shape, target_to_base, cancel):
    """Nearest categorical native cells, classified lazily; never a 3D preview.

    Sampling the exact native centre makes oblique/Overlay previews agree with
    the eventual segmentation's ordinary nearest-label rendering at every pixel.
    """
    require_memory(int(np.prod(shape))*5+BATCH*512,'Perfusion preview slice')
    values=np.full(shape,np.nan,np.float32)
    with cancellation_scope(cancel.is_set):
        for start in range(0,values.size,BATCH):
            check_cancelled()
            flat=np.arange(start,min(start+BATCH,values.size))
            rows,cols=np.unravel_index(flat,shape)
            points=np.asarray(plane.origin)+rows[:,None]*plane.row_step+cols[:,None]*plane.column_step
            points=target_to_base.points(points)
            indices,xyz=label_point_indices(source.mask,points)
            if len(indices):
                sampled,valid=values_at_centres(source,xyz)
                values.reshape(-1)[flat[indices[valid]]]=sampled[valid]
        check_cancelled()
    values.flags.writeable=False
    return values
