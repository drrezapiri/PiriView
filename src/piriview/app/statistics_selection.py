"""Explicit statistics inputs and one-shot Nav2 plane capture.

Selections belong to the analysis form; navigation only supplies a snapshot when
requested. Batch callers use the same request builder without a viewer.
"""
from dataclasses import dataclass, replace
import numpy as np
from piriview.app.statistics import (SourceChoice, binding, analysis_bindings,
    measurement_binding, fusion_sampling, spatial_sampling, selected_metrics,
    clinical_bindings)
from piriview.imaging.models import LoadedImageDataset
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.quantification.models import Grid, MetricRequest
from piriview.quantification.runs import Scope, digest
from piriview.quantification.registry import CLINICAL_METRICS, STANDARD_PET_METRICS, SCOPED_METRICS
from piriview.quantification.clinical import ClinicalOptions
from piriview.core.quantities import value_unit_label


@dataclass(frozen=True)
class CapturedPlane:
    reference_id: str
    reference_grid: Grid
    cell_id: int
    orientation: str
    slice_index: int
    origin: tuple
    row_step: tuple
    column_step: tuple
    shape: tuple
    title: str


def source_choices(imaging):
    """Catalogue choices are independent of active views and segmentation selection."""
    result=[SourceChoice(None,'Geometry only (mask)','No image values')]
    for descriptor in imaging.series():
        if isinstance(descriptor,FusionSeriesDescriptor):
            if all(isinstance(imaging.loaded_dataset(i),LoadedImageDataset) for i in (descriptor.base_dataset_id,descriptor.overlay_dataset_id)):
                result.append(SourceChoice(descriptor.dataset_id,'Fusion · '+descriptor.description,'Choose the original sources to include'))
        else:
            source=imaging.loaded_dataset(descriptor.dataset_id)
            if isinstance(source,LoadedImageDataset):
                result.append(SourceChoice(source.dataset_id,f'{source.modality or "Image"} · {descriptor.description}',value_unit_label(source.value_semantics)))
    return tuple(result)


def capture_plane(imaging,navigation,cell_id):
    if cell_id not in navigation.visible_cell_ids():
        raise ValueError('Choose a visible collage cell')
    context=navigation.context(cell_id)
    if not context or context.get('slab_mode','Off')!='Off':
        raise ValueError('Choose an image cell with Slab off')
    reference=imaging.reference_id(context.get('dataset_id',''))
    source=imaging.loaded_dataset(reference)
    if not isinstance(source,LoadedImageDataset):
        raise ValueError('Choose a cell containing a loaded scalar image')
    orientation=context['orientation'];index=context['slice']
    if orientation=='oblique':
        from piriview.imaging.oblique import plane_geometry
        stack=navigation.state(cell_id).oblique
        if stack is None:raise ValueError('Missing oblique plane definition')
        plane,shape=plane_geometry(stack,index),stack.shape
    else:
        view=imaging.plane(reference,orientation,index)
        plane,shape=view.geometry,view.pixels.shape
    snapshot=imaging.acquire_quantitative_snapshot(reference,imaging.catalog_revision)
    return CapturedPlane(reference,Grid(snapshot.values.shape,snapshot.affine),cell_id,orientation,index,
        tuple(plane.origin),tuple(plane.row_step),tuple(plane.column_step),tuple(shape),
        f'Cell {cell_id+1} · {source.description} · {orientation.capitalize()} · Slice {index+1}')


def plane_bindings(imaging,segmentation,selected,dataset_id,plane):
    if plane is None:raise ValueError('Choose a collage cell and capture its plane first')
    source=imaging.acquire_quantitative_snapshot(plane.reference_id,imaging.catalog_revision)
    if Grid(source.values.shape,source.affine)!=plane.reference_grid:
        raise ValueError('Captured plane reference geometry changed; capture the plane again')
    from piriview.imaging.geometry import PlaneGeometry
    physical_plane=PlaneGeometry(np.asarray(plane.origin),np.asarray(plane.row_step),np.asarray(plane.column_step))
    result=[]
    for seg_id,label in selected:
        item=segmentation.get(seg_id)
        mapping=segmentation.mapping(item,plane.reference_id,imaging.image_coordinate_mapping)
        if mapping.transform is None:raise ValueError('Review the captured plane-to-segmentation relationship first')
        physical=mapping.transform.inverse().plane(physical_plane)
        scope_id=f'plane:cell{plane.cell_id+1}:{plane.orientation}:slice{plane.slice_index+1}:'+digest((seg_id,physical.origin,physical.row_step,physical.column_step,plane.shape))
        scope=Scope(scope_id,'oblique_plane',plane_origin_lps_mm=tuple(float(v) for v in physical.origin),
            row_step_mm=tuple(float(v) for v in physical.row_step),column_step_mm=tuple(float(v) for v in physical.column_step),sampling_method='mapped_linear_v1')
        request=binding(imaging,segmentation,seg_id,label,dataset_id)[0]
        result.append(replace(request,spatial=spatial_sampling(imaging,segmentation,item,dataset_id,plane_shape=plane.shape),scope=scope,
            volume=replace(request.volume,scope_id=scope_id,sampling_policy='mapped_linear_v1',metrics=tuple(MetricRequest(k) for k in SCOPED_METRICS))))
    return tuple(result)


def has_pet_source(imaging,source_ids):
    for identity in source_ids:
        source=imaging.loaded_dataset(identity) if identity else None
        cal=getattr(source,'quantitative_calibration',None)
        if cal and cal.kind=='pet_suvbw' or str(getattr(source,'modality','')).upper() in ('PT','PET'):
            return True
    return False


def explicit_bindings(imaging,segmentation,measurements,regions,source_ids,scope='volume',*,axis='z',first=0,last=0,plane=None,measurement_id=None):
    if not source_ids or len(source_ids)>8 or len(set(source_ids))!=len(source_ids) or None in source_ids and len(source_ids)>1:
        raise ValueError('Choose 1–8 distinct original sources, or Geometry only')
    if len(regions)!=len(set(regions)) or len(regions)>256:
        raise ValueError('Choose distinct labels, up to 256')
    result=[]
    for source_id in source_ids:
        if scope=='measurement':
            result.extend(measurement_binding(imaging,measurements,measurement_id,source_id))
        elif scope=='oblique_plane':
            result.extend(plane_bindings(imaging,segmentation,regions,source_id,plane))
        else:
            result.extend(analysis_bindings(imaging,segmentation,None,regions,source_id,scope,axis=axis,first=first,last=last))
    if not result:raise ValueError('Select a segmentation and label')
    if len(result)>256:raise ValueError('At most 256 source/label/scope combinations per calculation')
    return fusion_sampling(imaging,segmentation,tuple(result)) if len(source_ids)>1 else tuple(result)


def configured_bindings(imaging,bindings,metric_ids,options=ClinicalOptions(),preset=None,*,automatic=True):
    """Share source-aware defaults and exact settings with interactive/batch runs."""
    ids=tuple(metric_ids)
    if automatic:
        ids=tuple(k for k in ids if k not in CLINICAL_METRICS)
        if has_pet_source(imaging,tuple(b.dataset_id for b in bindings)):
            ids=tuple(dict.fromkeys((*ids,*STANDARD_PET_METRICS)))
    result=selected_metrics(bindings,ids or ('region_count',),preset)
    if preset and preset.clinical_options:options=ClinicalOptions.from_record(preset.clinical_options)
    if options.method=='clinical_v1':options=replace(options,method='clinical_v2')
    return clinical_bindings(imaging,result,options)
