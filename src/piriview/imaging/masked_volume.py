"""Native-grid masked snapshots. Numerical preparation has no Qt dependencies.

NaN is the invalid-data sentinel; genuine finite zero remains valid. Integer
sources are promoted only when every source value is exactly representable.
"""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import shutil
from uuid import uuid4

import numpy as np

from piriview.core.cancellation import ComputationCancelled
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.relationships import CoordinateLink
from piriview.imaging.workspace import ImagingWorkspace
from piriview.segmentation.models import LabelMap, SegmentLabel, SegmentAssociation


def check_cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise ComputationCancelled("Mask Volume cancelled; no series published")


def affine(dataset):
    if not isinstance(dataset, LoadedImageDataset):
        raise ValueError("Select a loaded scalar image; RGB, masks and unavailable sources are unsupported")
    g = dataset.mpr_geometry
    if g is None:
        raise ValueError('Mask Volume requires loaded scalar sources with regular physical geometry')
    a = np.eye(4)
    a[:3, :3] = np.column_stack((g.column_step, g.row_step, g.slice_step))
    a[:3, 3] = g.origin
    return a


@dataclass(frozen=True)
class MaskRequest:
    workspace: ImagingWorkspace
    sources: tuple
    mask: object
    labels: tuple
    mappings: tuple
    fusion: object
    name: str
    crop: bool
    stamp: tuple
    creator: object


@dataclass(frozen=True)
class StagedMask:
    imaging: object
    segmentation: LabelMap


def capture(imaging, segmentation, target, mask_id, values, name, crop=True):
    if segmentation.stroke is not None or segmentation.contour_draft is not None:
        raise ValueError('Finish or cancel segmentation editing before creating a masked volume')
    descriptor = imaging.series_by_id(target)
    if descriptor is None:
        raise ValueError('Select an available series in the series list')
    ids = ((descriptor.base_dataset_id, descriptor.overlay_dataset_id)
           if isinstance(descriptor, FusionSeriesDescriptor) else (target,))
    sources = tuple(imaging.loaded_dataset(i) for i in ids)
    for source in sources:
        affine(source)
    mask = segmentation.get(mask_id)
    labels = tuple(l for l in mask.labels if l.value in values)
    if not labels or len(labels) != len(set(values)):
        raise ValueError('Choose one or more existing labels')
    reference = imaging.reference_id(target)
    if not set(values) <= {l.value for l in mask.labels_for(reference)}:
        raise ValueError('Selected labels are not associated with the selected image')
    mappings = []
    for source in sources:
        mapping = segmentation.mapping(mask, source.dataset_id, imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError(mapping.description)
        mappings.append(mapping.transform)
    if len(sources) == 2:
        pair = imaging.coordinate_transform(sources[0].dataset_id, sources[1].dataset_id)
        composed = mappings[0].inverse().then(mappings[1])
        if pair is None or not (np.allclose(pair.rotation, composed.rotation, atol=1e-8, rtol=0)
                and np.allclose(pair.translation, composed.translation, atol=1e-6, rtol=0)):
            raise ValueError('Mask and Fusion alignments disagree; review their physical relationships')
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 256:
        raise ValueError('Enter an output name of at most 256 characters')
    return MaskRequest(imaging.workspace_snapshot(), sources, mask, labels, tuple(mappings),
                       descriptor if len(ids) == 2 else None, name.strip(), bool(crop),
                       (imaging.catalog_revision, imaging.alignment_revision, segmentation.revision),
                       segmentation.new_attribution())


def masked_layer(source, mask, labels, mapping, crop, cancel, progress=lambda *args: None, *, copy_labels=False):
    check_cancelled(cancel)
    a = affine(source)
    from piriview.segmentation.service import sample_label_points
    source_to_mask = mapping.inverse()
    raw = source.volume
    if raw.dtype.kind not in 'iuf' or raw.dtype.itemsize > 8:
        raise ValueError('Unsupported numerical source type')
    if raw.dtype.kind in 'iu' and raw.dtype.itemsize == 8:
        # Check in bounded slices before conversion, not after lossy casting.
        for plane in raw:
            check_cancelled(cancel)
            if np.any(plane > 2**53) or (raw.dtype.kind == 'i' and np.any(plane < -2**53)):
                raise ValueError('64-bit integer values beyond exact float64 range are unsupported')
    output = np.full(raw.shape, np.nan, dtype=raw.dtype if raw.dtype.kind == 'f' else np.float64)
    categorical = np.zeros(raw.shape, mask.values.dtype) if copy_labels else None
    lo = np.array(raw.shape); hi = np.zeros(3, int)
    # At most 65,536 candidate centres per chunk; no full coordinate grid.
    n = raw.shape[1] * raw.shape[2]
    for z in range(raw.shape[0]):
        for start in range(0, n, 65536):
            check_cancelled(cancel)
            flat = np.arange(start, min(start+65536, n))
            rows, cols = flat // raw.shape[2], flat % raw.shape[2]
            points = np.column_stack((cols, rows, np.full(len(flat), z))) @ a[:3,:3].T + a[:3,3]
            # The same physical categorical adapter serves visible overlays and
            # quantitative masking, including its half-voxel tie/edge tolerance.
            sampled = sample_label_points(mask,points,source_to_mask)
            selected = np.isin(sampled, labels)
            selected &= np.isfinite(raw[z, rows, cols])
            rr, cc = rows[selected], cols[selected]
            output[z, rr, cc] = raw[z, rr, cc]
            if categorical is not None:
                categorical[z, rr, cc] = sampled[selected]
            if len(rr):
                lo = np.minimum(lo, (z, rr.min(), cc.min()))
                hi = np.maximum(hi, (z+1, rr.max()+1, cc.max()+1))
        progress((z+1)/raw.shape[0], 'Masking original numerical samples…')
    if np.any(hi <= lo):
        raise ValueError('Selected labels contain no valid samples on this source grid')
    if crop:
        bounds = tuple(slice(int(x), int(y)) for x, y in zip(lo, hi))
        output = output[bounds].copy()
        if categorical is not None:
            categorical = categorical[bounds].copy()
        a[:3, 3] += a[:3, :3] @ lo[::-1]
    check_cancelled(cancel)
    return (output, a, categorical) if copy_labels else (output, a)


def prepare(request, destination, cancel, progress=lambda *args: None):
    """Publish files as one durable folder; live series publication is separate."""
    from piriview.project.exporting import new_export_folder
    import nibabel as nib
    destination = Path(destination)
    with new_export_folder(destination) as stage:
        metadata = []
        copied = None
        for i, (source, mapping) in enumerate(zip(request.sources, request.mappings)):
            def layer_progress(fraction, message):
                progress((i + .9*fraction)/len(request.sources),
                         f'Layer {i+1}/{len(request.sources)}: {message}')
            if i == 0:
                values, a, categorical = masked_layer(source, request.mask, tuple(l.value for l in request.labels),
                    mapping, request.crop, cancel, layer_progress, copy_labels=True)
                labels = tuple(SegmentLabel(l.value,l.name,l.color,visible=l.visible,locked=False,
                    created_by=request.creator,origin='derived') for l in request.labels)
                copied = LabelMap('seg:'+uuid4().hex, '', request.name+' — Segmentation', categorical, a,
                    source.dataset_id, labels, 'MASK-01 independent snapshot of '+request.mask.segmentation_id,
                    opacity=request.mask.opacity, created_by=request.creator)
                del categorical
                from piriview.segmentation.exporting import export_labelmap
                export_labelmap(copied, stage/'segmentation.nii.gz')
                from piriview.project.sources import hash_file
                copied_hash = hash_file(stage/'segmentation.nii.gz')
            else:
                # One editable categorical field on the derived base grid is
                # shared by both layers; images keep their distinct native grids.
                base_to_source = request.mappings[0].inverse().then(mapping)
                values, a = masked_layer(source, copied, tuple(l.value for l in copied.labels),
                    base_to_source, request.crop, cancel, layer_progress)
            from piriview.rendering.window_level import masked_display_defaults
            preferred = ((request.fusion.window_center,request.fusion.window_width)
                         if request.fusion and i==0 else (source.window_center,source.window_width))
            defaults = masked_display_defaults(values,*preferred,ct=source.value_semantics.unit_code=='HU',
                                               cancel=lambda:check_cancelled(cancel))
            progress((i+.9)/len(request.sources), f'Saving numerical layer {i+1}/{len(request.sources)}…')
            record = dict(format='PiriView masked volume', version=1,
                description=request.name + ((' — Masked base' if i == 0 else ' — Masked overlay') if request.fusion else ''),
                modality=source.modality, frame_uid=source.mpr_geometry.frame_of_reference_uid,
                window_center=defaults['window_center'], window_width=defaults['window_width'],
                display_defaults=defaults, source_window=[source.window_center,source.window_width],
                photometric_interpretation=source.photometric_interpretation,
                semantics=asdict(source.value_semantics), pet_units=asdict(source.pet_units),
                calibration=source.quantitative_calibration.record() if source.quantitative_calibration else None,
                source_id=source.dataset_id, source_affine_lps=affine(source).tolist(),
                fusion_id=request.fusion.dataset_id if request.fusion else None,
                segmentation_id=request.mask.segmentation_id,
                mask_revision=request.stamp[2], original_mask_affine_lps=request.mask.affine.tolist(),
                original_mask_shape=list(request.mask.values.shape),
                labels=[dict(value=l.value, label_id=l.label_id, name=l.name) for l in request.labels],
                copied_segmentation=dict(segmentation_id=copied.segmentation_id, name=copied.name,
                    labels=[asdict(l) for l in copied.labels], opacity=copied.opacity,
                    affine_lps=copied.affine.tolist(), shape=list(copied.values.shape),
                    created_by=asdict(copied.created_by), file='segmentation.nii.gz',
                    sha256=copied_hash,
                    categorical_policy='Selected labels sampled on masked base native centres; shared by both layers'),
                crop=request.crop, affine_lps=a.tolist(), validity='finite samples; NaN excluded',
                source_to_mask=asdict(mapping.inverse()),
                source_to_copied_mask=asdict((request.mappings[0].inverse().then(mapping)).inverse()))
            image = nib.Nifti2Image(values.transpose(2, 1, 0), np.diag([-1., -1., 1., 1.]) @ a)
            image.header.set_xyzt_units('mm')
            image.header.extensions.append(nib.nifti1.Nifti1Extension(6, json.dumps(record, allow_nan=False).encode()))
            nib.save(image, stage / f'layer_{i}.nii.gz')
            valid = nib.Nifti2Image(np.isfinite(values).astype(np.uint8).transpose(2, 1, 0), image.affine)
            valid.header.set_xyzt_units('mm')
            nib.save(valid, stage / f'layer_{i}_validity.nii.gz')
            metadata.append(record)
            check_cancelled(cancel)
            del image, valid, values
        (stage/'manifest.json').write_text(json.dumps(dict(layers=metadata,
            fusion=asdict(request.fusion) if request.fusion else None,
            overlay_to_base=asdict(request.mappings[1].inverse().then(request.mappings[0])) if request.fusion else None),
            indent=2, allow_nan=False), encoding='utf-8')
        check_cancelled(cancel)
    return destination


def staged_workspace(request, folder, cancel=None):
    from piriview.imaging.file_loader import load_file, image_dataset
    from piriview.imaging.service import ImagingService
    descriptors, datasets = [], []
    for i in range(len(request.sources)):
        check_cancelled(cancel)
        volume = load_file(Path(folder)/f'layer_{i}.nii.gz')[0]
        descriptors.append(volume.descriptor)
        datasets.append(image_dataset(volume))
    links = list(request.workspace.links)
    if request.fusion:
        old = next((l for l in links if {l.first_dataset_id, l.second_dataset_id} ==
                    {s.dataset_id for s in request.sources}), None)
        if old is not None:
            links.append(CoordinateLink(datasets[0].dataset_id, datasets[1].dataset_id,
                datasets[0].mpr_geometry.frame_of_reference_uid, datasets[1].mpr_geometry.frame_of_reference_uid,
                old.mapping(request.sources[0].dataset_id)))
        # The per-layer defaults were calculated once in the worker and persisted.
        base_defaults, overlay_defaults = (d.masked_metadata['display_defaults'] for d in datasets)
        pet = request.fusion.pet_display
        low, high = overlay_defaults['value_range']
        if high < pet.minimum or low > pet.maximum:
            pet = replace(pet,minimum=min(0.,low) if low>=0 else low,
                          maximum=max(high,low+max(1e-9,abs(low)*1e-6)))
        descriptors.append(replace(request.fusion, dataset_id='fusion:'+uuid4().hex,
            base_dataset_id=datasets[0].dataset_id, overlay_dataset_id=datasets[1].dataset_id,
            description=request.name, image_count=datasets[0].slice_count,
            window_center=base_defaults['window_center'],window_width=base_defaults['window_width'],pet_display=pet))
    imaging = ImagingService.from_workspace(ImagingWorkspace(
        request.workspace.descriptors+tuple(descriptors), request.workspace.datasets+tuple(datasets), tuple(links)))
    record = datasets[0].masked_metadata['copied_segmentation']
    from piriview.project.sources import hash_file
    if record['file'] != 'segmentation.nii.gz' or hash_file(Path(folder)/record['file']) != record['sha256']:
        raise ValueError('Copied segmentation file changed during preparation')
    check_cancelled(cancel)
    import nibabel as nib
    stored = nib.load(Path(folder)/record['file'])
    matrix = np.asarray(record['affine_lps'])
    if not np.array_equal(stored.affine,(np.diag([-1.,-1.,1.,1.])@matrix).astype(np.float32)):
        raise ValueError('Copied segmentation file geometry changed')
    values = np.asanyarray(stored.dataobj).transpose(2,1,0)
    if values.shape != datasets[0].shape or values.dtype.kind not in 'iu':
        raise ValueError('Copied segmentation grid does not match the derived base')
    allowed = {l.value for l in request.labels}
    for labels, plane in zip(values,datasets[0].volume):
        check_cancelled(cancel)
        if not np.array_equal(labels!=0,np.isfinite(plane)) or not set(np.unique(labels)) <= allowed|{0}:
            raise ValueError('Copied labels do not match the applied anatomical mask')
    from piriview.core.provenance import attribution_from_dict
    labels = tuple(SegmentLabel(**{**l,'color':tuple(l['color']),'key_contours':(),
        'created_by':attribution_from_dict(l['created_by'])}) for l in record['labels'])
    copied = LabelMap(record['segmentation_id'],'',record['name'],values,matrix,datasets[0].dataset_id,
        labels,'MASK-01 independent snapshot of '+request.mask.segmentation_id,opacity=record['opacity'],
        associations=tuple(SegmentAssociation(d.dataset_id) for d in datasets),
        created_by=attribution_from_dict(record['created_by']))
    from piriview.segmentation.service import SegmentationService
    SegmentationService.validate_associations(copied,copied.image_associations)
    for source in datasets:
        if imaging.image_coordinate_mapping(copied.target_dataset_id,source.dataset_id).transform is None:
            raise ValueError('Copied segmentation alignment is unavailable')
    check_cancelled(cancel)
    return StagedMask(imaging,copied)


def publish(imaging, segmentation, request, staged):
    def check_stamp():
        if request.stamp != (imaging.catalog_revision, imaging.alignment_revision, segmentation.revision):
            raise ValueError('Sources, alignment or segmentation changed; create the masked volume again')
        if segmentation.stroke is not None or segmentation.contour_draft is not None:
            raise ValueError('Finish or cancel segmentation editing before publishing a masked volume')
    def peer_commit():
        check_stamp()
        segmentation.add_snapshots((staged.segmentation,),expected_revision=request.stamp[2])
    check_stamp()
    imaging.adopt_workspace(staged.imaging, before_adopt=peer_commit)


def export_result(folder, destination, cancel):
    from piriview.project.exporting import new_export_folder
    with new_export_folder(destination) as stage:
        for source in Path(folder).iterdir():
            check_cancelled(cancel)
            shutil.copyfile(source, stage/source.name)
        check_cancelled(cancel)
