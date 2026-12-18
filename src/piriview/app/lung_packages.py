"""Capture/revalidate/publish a package through existing case and segmentation owners."""
from dataclasses import dataclass
import numpy as np
from piriview.core.events import ViewerEvent
from piriview.segmentation import perfusion
from piriview.segmentation.editing import native_slice
from piriview.segmentation.packages import ProcessingPackage
from piriview.segmentation.lung_packages import PackageInput
from . import lung_perfusion, lung_results


@dataclass(frozen=True)
class PackageJob:
    request: PackageInput
    navigation: object
    generation: int


def eligible(controller,fusion_id,segmentation_id):
    source=lung_perfusion.capture(controller,fusion_id)
    fusion=controller.imaging.fusion_descriptor(fusion_id)
    if segmentation_id not in {r.segmentation_id for r in lung_results.results(controller,fusion_id) if r.category=='Perfusion'}:
        raise ValueError('Select an original threshold-generated perfusion result; anatomy and POST PROCESS results are not inputs.')
    item=controller.segmentation.get(segmentation_id)
    if (item.target_dataset_id!=source.background.dataset_id or item.values.shape!=source.mask.values.shape
            or not np.allclose(item.affine,source.mask.affine,rtol=0,atol=1e-6)
            or {l.value for l in item.labels}!={1,2}
            or any({l.value for l in item.labels_for(i)}!={1,2} for i in (fusion.base_dataset_id,fusion.overlay_dataset_id))):
        raise ValueError('Perfusion labels, grid or source associations are incompatible with the masked Fusion')
    if controller.segmentation.is_read_only_mask(segmentation_id):raise ValueError('Reference-only segmentation cannot be processed')
    return source,item


def capture(controller,fusion_id,segmentation_id,package):
    ProcessingPackage.from_record(package.record())
    source,item=eligible(controller,fusion_id,segmentation_id)
    current=None
    if any(s.scope=='slice' for s in package.steps):
        cell,plane,shape,transform=lung_perfusion.preview_target(controller,source)
        if controller.navigation.slab_settings(cell).mode.value!='Off':raise ValueError('Disable slab for Current slice processing')
        axis,index=native_slice(item,transform.plane(plane))
        current=(2-axis,index)
    planes=tuple(current if s.scope=='slice' else (('axial','coronal','sagittal').index(s.orientation),0) for s in package.steps)
    names={m.name for m in controller.segmentation.maps()};number=1
    while f'POST PROCESS {number}' in names:number+=1
    request=PackageInput(source,item,package,planes,
        controller.segmentation.effect_locks(item,controller.imaging.image_coordinate_mapping),f'POST PROCESS {number}')
    return PackageJob(request,controller.navigation.workspace_snapshot(),controller.navigation.presentation_generation)


def publish(controller,job,result):
    controller.require_presentation_transition()
    source,item=eligible(controller,job.request.source.fusion_id,job.request.original.segmentation_id)
    if (source.stamp!=job.request.source.stamp or lung_perfusion.source_key(source)!=lung_perfusion.source_key(job.request.source)
            or item is not job.request.original or controller.navigation.presentation_generation!=job.generation
            or controller.navigation.workspace_snapshot()!=job.navigation):
        raise ValueError('Case, source or views changed; no package result published')
    controller.segmentation.add_snapshots((result,),expected_revision=source.stamp[2])
    controller.segmentation.select((result.segmentation_id,1))
    controller._emit(ViewerEvent(topic='segments_changed'))
