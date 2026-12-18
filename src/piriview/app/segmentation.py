"""Bind segment editing to explicit cells and existing image coordinate mappings."""
from dataclasses import dataclass,field
import numpy as np
from piriview.core.events import ViewerEvent
from piriview.core.slab import SlabMode
from piriview.imaging.file_models import GridReference, ImageKind
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.mpr import extract_plane
from piriview.segmentation.editing import native_slice
from piriview.app.segment_contours import ContourControllerMixin
from piriview.app.segment_planes import PlaneEditingMixin
from piriview.app.segment_intensity import FusionIntensityMixin


@dataclass(frozen=True)
class EditTarget:
    cell_id: int
    dataset_id: str
    source_id: str
    plane: object
    source_plane: object
    shape: tuple
    stamp: tuple
    footprint: object | None = None
    pixels: object = field(default=None,compare=False,repr=False)


@dataclass(frozen=True)
class EffectJob:
    draft: object
    revision: int
    request: object


class SegmentationController(ContourControllerMixin,PlaneEditingMixin,FusionIntensityMixin):
    def __init__(self, navigation, imaging, service, emit, derived_views=None, editable=lambda:True):
        self.navigation, self.imaging, self.service, self.emit = navigation, imaging, service, emit
        self.derived_views = derived_views if derived_views is not None else {}
        self.editable=editable

    def physical_draft(self):
        draft=self.service.stroke or self.service.contour_draft
        return draft if draft is not None and getattr(draft.target,'footprint',None) is not None else None

    def source_id(self, cell_id):
        adapter = self.derived_views.get(cell_id)
        identity = adapter.source_id if adapter is not None else (self.navigation.context(cell_id) or {}).get('dataset_id', '')
        return self.imaging.reference_id(identity)

    def changed(self, *, preview=False):
        self.emit(ViewerEvent(topic="segment_preview" if preview else "segments_changed"))

    def source(self, cell_id):
        if cell_id is None or not self.navigation.is_cell_visible(cell_id):
            raise ValueError("Select a visible image cell")
        state = self.navigation.state(cell_id)
        context = self.navigation.context(cell_id) or {}
        identity = context.get("dataset_id", "")
        source = self.source_id(cell_id)
        dataset = self.imaging.loaded_dataset(source)
        if (not state.assigned and cell_id not in self.derived_views) or dataset is None or dataset.mpr_geometry is None or isinstance(dataset, GridReference) and dataset.kind != ImageKind.SEGMENTATION:
            raise ValueError("Segmentation editing requires a volume with valid physical geometry")
        return state, identity, source, dataset

    def target(self, cell_id):
        if not self.editable():raise ValueError('This case does not permit segmentation editing')
        state, identity, source, dataset = self.source(cell_id)
        adapter=self.derived_views.get(cell_id)
        if adapter is None and (state.orientation == "oblique" or self.navigation.slab_settings(cell_id).mode != SlabMode.OFF):
            raise ValueError("Use a native axial, coronal or sagittal view with Slab Off to paint")
        item, label = self.service.label()
        if label not in item.labels_for(source):
            raise ValueError("Select a segment associated with this image")
        if self.service.is_read_only_mask(item.segmentation_id):raise ValueError('Reference-only segmentation cannot be edited')
        mapping = self.service.mapping(item, source, self.imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError("Segment alignment is pending; review its reference and associated series")
        if adapter is not None:
            context=getattr(adapter,'segmentation_context',lambda:None)()
            if context is None:raise ValueError('Segmentation editing requires a current, complete vessel-orthogonal plane; CPR is display only')
            geometry,shape,pixels,stamp=context
            from piriview.segmentation.plane_editing import PlaneFootprint
            plane=mapping.transform.inverse().plane(geometry)
            footprint=PlaneFootprint.from_geometry(plane,shape)
            stamp=(stamp,self.imaging.catalog_revision,self.imaging.alignment_revision,
                self.service.selected,id(item.values),adapter.transform)
            return EditTarget(cell_id,source,source,geometry,plane,shape,stamp,footprint,pixels)
        image = extract_plane(dataset, state.orientation, state.slice_index)
        plane = mapping.transform.inverse().plane(image.geometry)
        native_slice(item, plane)
        stamp = (state.orientation, state.slice_index, self.imaging.catalog_revision,
                 self.imaging.alignment_revision, self.navigation.view_transform(cell_id), self.service.selected,
                 self.fusion_intensity_stamp(cell_id))
        return EditTarget(cell_id, identity, source, image.geometry, plane, image.pixels.shape, stamp)

    def threshold_units(self, cell_id):
        _, _, _, dataset = self.source(cell_id)
        if not isinstance(dataset, LoadedImageDataset):
            raise ValueError("Threshold brush requires a scalar source image, not a standalone mask")
        if dataset.source_value_semantics is not None:
            return dataset.value_semantics.unit_label
        if dataset.value_semantics.quantity == 'mass_density':
            return dataset.value_semantics.unit_label
        return "HU" if dataset.modality.strip().upper() == "CT" else "intensity"

    def _effect_locks(self, item):
        fields = self.service.effect_locks(item, self.imaging.image_coordinate_mapping)
        sources = {item.target_dataset_id}
        try:
            sources.add(self.source_id(self.navigation.active_cell_id()))
        except (KeyError,ValueError):
            pass
        for identity in sorted(sources):
            source = self.imaging.loaded_dataset(identity)
            if getattr(source, 'masked_metadata', None):
                from piriview.imaging.masked_volume import affine
                from piriview.segmentation.effects import LockField
                mapping=self.service.mapping(item,identity,self.imaging.image_coordinate_mapping)
                if mapping.transform is None:
                    raise ValueError('Mask validity coverage requires an approved alignment')
                transform=np.eye(4)
                transform[:3,:3]=np.asarray(mapping.transform.rotation).reshape(3,3)
                transform[:3,3]=mapping.transform.translation
                matrix = np.linalg.inv(affine(source)) @ transform @ item.affine
                fields += (LockField(source.volume, matrix, None),)
        return fields

    @staticmethod
    def _validate_threshold(threshold):
        if threshold is None:
            return None
        if not isinstance(threshold, (tuple, list)) or len(threshold) != 2:
            raise ValueError("Threshold range needs minimum and maximum values")
        minimum, maximum = (float(value) for value in threshold)
        if not np.isfinite((minimum, maximum)).all():
            raise ValueError("Threshold values must be finite")
        if minimum > maximum:
            raise ValueError("Minimum threshold must be less than or equal to maximum threshold")
        return minimum, maximum

    def reason(self, cell_id, threshold=None):
        try:
            self.target(cell_id)
            _, label = self.service.label()
            if label.locked or not label.visible:
                return "Show and unlock the selected segment to paint"
            if threshold is not None:
                self.validate_intensity(cell_id, threshold)
                self.threshold_units(cell_id)
                if self.fusion_for_cell(cell_id) is not None:
                    self.intensity_fields(cell_id,self.service.label()[0],threshold)
            return ""
        except (ValueError, KeyError) as error:
            return str(error)

    def new(self, cell_id, name, map_id=None):
        if not self.editable():raise ValueError('This case does not permit segmentation editing')
        _, _, source, dataset = self.source(cell_id)
        if isinstance(dataset, GridReference) and map_id is None:
            map_id = next((item.segmentation_id for item in self.service.maps() if item.native_view_id == source), None)
            if map_id is None:
                raise ValueError("Select the original mask before adding a segment")
        if map_id is not None:
            item = self.service.get(map_id)
            if source not in {a.target_dataset_id for a in item.image_associations}:
                raise ValueError("Select a labelmap associated with the active image")
            if any(a.target_dataset_id == source and a.label_values is not None for a in item.image_associations):
                raise ValueError("Create labels from an all-label reference view, or adjust Associated series first")
        geometry = dataset.mpr_geometry
        affine = np.eye(4)
        affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
        affine[:3, 3] = geometry.origin
        result = self.service.create_segment(source, dataset.shape, affine, name, map_id=map_id)
        self.changed()
        return result

    def new_segmentation(self, cell_id, name):
        if not self.editable():raise ValueError('This case does not permit segmentation editing')
        _, _, source, dataset = self.source(cell_id)
        if isinstance(dataset, GridReference):
            raise ValueError('Select an original image to create a segmentation')
        geometry = dataset.mpr_geometry
        affine = np.eye(4)
        affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
        affine[:3, 3] = geometry.origin
        result = self.service.create_segmentation(source, dataset.shape, affine, name)
        self.changed()
        return result

    def select(self, cell_id, identity):
        if identity is not None:
            if cell_id is None or not self.navigation.is_cell_visible(cell_id):
                raise ValueError("Select a visible image cell")
            source = self.source_id(cell_id)
            item, label = self.service.label(identity)
            if label not in item.labels_for(source):
                raise ValueError("This segment is not associated with the selected image")
        self.service.select(identity)
        self.changed()

    def cancel_if_stale(self):
        draft = self.service.stroke or self.service.contour_draft
        if draft is None:
            return False
        try:
            if getattr(draft, "volume_context", None) is not None:
                cell = self.navigation.active_cell_id()
                current = self.target(cell)
                item, label = self.service.label()
                valid = (current.footprint is None and label.visible and not label.locked and
                         draft.original.values is item.values and
                         draft.volume_context == (self.imaging.catalog_revision, self.imaging.alignment_revision,
                             self.service.selected, current.source_id, self.fusion_intensity_stamp(cell), self.service.revision))
            else:
                valid = self.navigation.active_cell_id() == draft.target.cell_id and self.target(draft.target.cell_id) == draft.target
        except (ValueError, KeyError):
            valid = False
        if not valid:
            self.service.cancel_stroke()
        return not valid

    def _threshold_qualifier(self, target, threshold):
        if self.fusion_for_cell(target.cell_id) is not None:
            return self.fusion_qualifier(target,threshold)
        minimum, maximum = self._validate_threshold(threshold)
        state, _, source, dataset = self.source(target.cell_id)
        if source != target.source_id or not isinstance(dataset, LoadedImageDataset):
            raise ValueError("Threshold brush requires a scalar source image")
        image = extract_plane(dataset, state.orientation, state.slice_index)
        if image.geometry is None or image.pixels.ndim != 2:
            raise ValueError("Threshold brush requires a scalar plane with valid physical geometry")
        item, _ = self.service.label()
        mapping = self.service.mapping(item, source, self.imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError("Segment alignment is pending; review its reference and associated series")
        plane = image.geometry
        steps = np.column_stack((plane.row_step, plane.column_step))
        inverse = np.linalg.inv(steps.T @ steps) @ steps.T
        shape = np.asarray(image.pixels.shape)

        def qualifies(points):
            mapped = mapping.transform.points(points)
            delta = mapped - np.asarray(plane.origin)
            coordinates = delta @ inverse.T
            projected = coordinates @ steps.T
            on_plane = np.linalg.norm(delta - projected, axis=1) <= 1e-3
            nearest = np.floor(coordinates + .5 + 1e-8).astype(np.int64)
            inside = on_plane & np.all((nearest >= 0) & (nearest < shape), axis=1)
            selected = np.zeros(len(points), dtype=bool)
            if np.any(inside):
                rows, columns = nearest[inside].T
                values = image.pixels[rows, columns]
                selected[inside] = np.isfinite(values) & (values >= minimum) & (values <= maximum)
            return selected

        return qualifies

    def gesture(self, cell_id, phase, point, radius, erase, threshold=None):
        if phase == "cancel":
            self.service.cancel_stroke(); self.changed(preview=True); return
        if phase == "begin":
            if point is None:
                return
            if self.navigation.active_cell_id() != cell_id:
                raise ValueError("Select the painting cell first")
            target = self.target(cell_id)
            selection=None
            if target.footprint is not None:
                selection=np.isfinite(target.pixels)
                if threshold is not None:
                    low,high=self._validate_threshold(threshold)
                    selection &= (target.pixels>=low)&(target.pixels<=high)
                selection.flags.writeable=False
            qualifier = self._threshold_qualifier(target, threshold) if threshold is not None and selection is None else None
            source = self.imaging.loaded_dataset(target.source_id)
            if selection is None and getattr(source, 'masked_metadata', None):
                limit = float(np.finfo(source.volume.dtype).max)
                qualifier = self._threshold_qualifier(target, threshold or (-limit, limit))
            description = ("Threshold Brush Remove" if erase else "Threshold Brush Add") if threshold is not None else ""
            self.service.begin_stroke(target, target.source_plane, radius, erase, qualifier, description,plane_selection=selection)
        self.cancel_if_stale()
        draft = self.service.stroke
        if draft is None or draft.effect or draft.target.cell_id != cell_id:
            return
        target = draft.target
        valid = point is not None and np.isfinite(point).all() and all(-.5 <= p < n-.5 for p, n in zip(point, target.shape))
        self.service.extend_stroke(target.source_plane.patient_point(*point) if valid else None, self.imaging.image_coordinate_mapping)
        if phase == "finish":
            self.service.finish_stroke()
        self.changed(preview=phase != "finish")

    def preview_threshold(self, cell_id, threshold, *, erase=False):
        """Threshold original scalar samples on the addressed native mask slice."""
        from piriview.segmentation.effects import native_plane_batches
        self.service.cancel_stroke()
        if self.navigation.active_cell_id() != cell_id:
            raise ValueError("Select the threshold cell first")
        target = self.target(cell_id)
        if target.footprint is not None:
            from piriview.segmentation.effects import calculate_effect
            job=self.prepare_effect(cell_id,threshold,erase=erase)
            return self.accept_effect(job,calculate_effect(job.request))
        qualifier = self._threshold_qualifier(target, threshold)
        item, _ = self.service.label()
        count = self.service.preview_effect(
            target, target.source_plane, native_plane_batches(item, target.source_plane),
            erase=erase, qualifier=qualifier, resolver=self.imaging.image_coordinate_mapping,
            description="Current-slice Threshold Remove" if erase else "Current-slice Threshold Add")
        self.changed(preview=True)
        return count

    def apply_effect(self, cell_id):
        draft = self.service.stroke
        if draft is None or not draft.effect:
            raise ValueError("Preview a segment effect before applying")
        if (cell_id != draft.target.cell_id and draft.volume_context is None) or self.cancel_if_stale():
            self.service.cancel_stroke()
            self.changed(preview=True)
            raise ValueError("The effect target changed; preview again")
        self.service.finish_stroke()
        self.changed()

    def prepare_effect(self, cell_id, threshold, *, kind="threshold", erase=False,
                       scope="slice", slice_range=None, point=None, connectivity=4,
                       min_contacts=1, max_area_cm2=100., max_volume_ml=100.,
                       smart_seed=None, seed_voxel=None):
        """Capture immutable original grids and reviewed mappings for a worker."""
        from piriview.segmentation.effects import EffectRequest
        from piriview.segmentation.editing import readonly
        self.service.cancel_stroke()
        if self.navigation.active_cell_id() != cell_id:
            raise ValueError("Select the effect cell first")
        target = self.target(cell_id)
        if smart_seed is not None and (kind != "seeded3d" or target.footprint is not None or self.fusion_for_cell(cell_id) is not None and (smart_seed.auto_threshold or smart_seed.compact)):
            raise ValueError("Smart seed requires a native scalar image; select the original CT")
        threshold = self.validate_intensity(cell_id,threshold)
        if threshold is None:
            raise ValueError("Set the source threshold range")
        self.threshold_units(cell_id)
        state, _, source, dataset = self.source(cell_id)
        if kind not in ("threshold", "seeded", "seeded3d") or scope not in ("slice", "volume", "range"):
            raise ValueError("Choose a supported segment effect and scope")
        item, label = self.service.label()
        physical=target.footprint is not None
        if physical and (kind=='seeded' or kind=='threshold' and scope=='slice'):
            return self.prepare_plane_effect(target,threshold,kind=kind,erase=erase,point=point,
                connectivity=connectivity,min_contacts=min_contacts,max_area_cm2=max_area_cm2)
        axis, index = (0,0) if physical else native_slice(item, target.source_plane)
        plane = (2-axis, index) if kind == "seeded" or (scope == "slice" and kind == "threshold") else None
        if kind == "seeded3d" and scope == "slice":
            raise ValueError("Choose whole volume or a slice range for 3D growth")
        image_range = None
        if scope == "range" and kind != "seeded":
            image_axis = 0 if physical else ("axial", "coronal", "sagittal").index(state.orientation)
            if (not isinstance(slice_range, (tuple, list)) or len(slice_range) != 2 or
                    any(type(n) is not int for n in slice_range) or
                    not 0 <= slice_range[0] <= slice_range[1] < dataset.shape[image_axis]):
                raise ValueError("Choose an ordered slice range inside the source image")
            image_range = (image_axis, *slice_range)
        seed = None
        if seed_voxel is not None and smart_seed is not None:
            seed = tuple(seed_voxel)
        elif kind in ("seeded", "seeded3d"):
            if (point is None or len(point) != 2 or not np.isfinite(point).all() or
                    not all(-.5 <= p < n-.5 for p, n in zip(point, target.shape))):
                raise ValueError("Click a seed inside the image")
            if physical:
                pixel=np.clip(np.floor(np.array(point)+.5).astype(int),0,np.array(target.shape)-1)
                if not np.isfinite(target.pixels[tuple(pixel)]):raise ValueError('Click a finite source sample inside the physical plane')
            inverse = np.linalg.inv(item.affine)
            xyz = inverse[:3, :3] @ target.source_plane.patient_point(*point) + inverse[:3, 3]
            voxel = np.floor(xyz + .5 + 1e-8).astype(np.int64)[::-1]
            seed = tuple(int(voxel[a]) for a in range(3) if plane is None or a != plane[0])
        image, matrix = self.effect_source_snapshot(item, source, dataset)
        locks = self._effect_locks(item)
        fields = self.intensity_fields(cell_id,item,threshold)
        scalar_threshold = (-1e300,1e300) if fields else threshold
        name = "Seeded 3D Grow" if kind == "seeded3d" else "Seeded 2D Grow" if kind == "seeded" else {
            "slice": "Current-slice Threshold", "volume": "3D Threshold", "range": "Slice-range Threshold"}[scope]
        draft = self.service.reserve_effect(target, erase=erase, description=name + (" Remove" if erase else " Add"))
        request = EffectRequest(item, label.value, image, matrix, locks, scalar_threshold, bool(erase),
                                draft.cancel_event, self.service.HISTORY_BYTES, kind, plane,
                                image_range, seed, connectivity, min_contacts, max_area_cm2, max_volume_ml,
                                intensity_fields=fields, smart_seed=smart_seed)
        if smart_seed is not None:
            draft.volume_context = (self.imaging.catalog_revision, self.imaging.alignment_revision,
                                    self.service.selected, target.source_id, self.fusion_intensity_stamp(cell_id), self.service.revision)
        return EffectJob(draft, self.service.revision, request)

    def effect_source_snapshot(self, item, source, dataset):
        """One reviewed original-image mapping for effects and contour refinement."""
        from piriview.segmentation.editing import readonly
        geometry = dataset.mpr_geometry
        affine = np.eye(4)
        affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
        affine[:3, 3] = geometry.origin
        mapping = self.service.mapping(item, source, self.imaging.image_coordinate_mapping)
        transform = np.eye(4)
        transform[:3, :3] = np.asarray(mapping.transform.rotation).reshape(3, 3)
        transform[:3, 3] = mapping.transform.translation
        return readonly(dataset.volume.view()), readonly(np.linalg.inv(affine) @ transform @ item.affine)

    def accept_effect(self, job, result):
        if self.service.stroke is not job.draft or self.cancel_if_stale():
            raise ValueError("The effect target changed; preview again")
        self.service.accept_effect(job.draft, job.revision, result)
        if job.draft.volume_context is not None:
            job.draft.volume_context = (*job.draft.volume_context[:-1], self.service.revision)
        self.changed(preview=True)
        return len(result.indices)

    def prepare_postprocess(self, cell_id, *, operation, scope="slice", orientation="axial",
                            radius_mm=1., size_limit=0.):
        from piriview.segmentation.postprocessing import PostprocessRequest, OPERATIONS, validate_request
        from threading import Event
        self.service.cancel_stroke()
        if self.navigation.active_cell_id() != cell_id:
            raise ValueError("Select the post-processing cell first")
        target = self.target(cell_id)
        if target.footprint is not None and scope=='slice':
            return self.prepare_plane_postprocess(target,operation,radius_mm,size_limit)
        item, label = self.service.label()
        axis, index = (2,0) if target.footprint is not None else native_slice(item, target.source_plane)
        plane = (2-axis, index)
        if scope == "slices":
            if orientation not in ("axial", "coronal", "sagittal"):
                raise ValueError("Choose a native axial, coronal or sagittal orientation")
            plane = (("axial", "coronal", "sagittal").index(orientation), 0)
        request = PostprocessRequest(item, label.value, operation, scope, plane, radius_mm,
                                    size_limit, self._effect_locks(item),
                                    Event(), self.service.HISTORY_BYTES)
        validate_request(request)
        draft = self.service.reserve_effect(target, erase=False, description=OPERATIONS[operation])
        from dataclasses import replace
        request = replace(request, cancel_event=draft.cancel_event)
        return EffectJob(draft, self.service.revision, request)

    def preview_volume_threshold(self, cell_id, threshold, *, erase=False, slice_range=None):
        from piriview.segmentation.effects import calculate_effect
        job = self.prepare_effect(cell_id, threshold, erase=erase,
                                  scope="range" if slice_range is not None else "volume", slice_range=slice_range)
        try:
            return self.accept_effect(job, calculate_effect(job.request))
        except Exception:
            if self.service.stroke is job.draft:
                self.service.cancel_stroke()
            self.changed(preview=True)
            raise

    def cursor_radii(self, cell_id, radius, threshold=None):
        if self.reason(cell_id, threshold):
            return None
        target = self.target(cell_id)
        return tuple(radius/float(np.linalg.norm(step)) for step in (target.plane.row_step, target.plane.column_step))

    def locate_element(self, cell_id, snapshot, value):
        self.service.validate_elements(snapshot, (value,))
        state, _, source, dataset = self.source(cell_id)
        if cell_id in self.derived_views:
            raise ValueError('Locate uses native source slices; select an original CT view. Element management remains volumetric.')
        if state.orientation == "oblique":
            raise ValueError("Choose a native plane to locate an element")
        item, _ = self.service.label()
        mapping = self.service.mapping(item, source, self.imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError("Coordinate alignment is pending")
        element = next(e for e in snapshot.elements if e.value == value)
        xyz = dataset.mpr_geometry.voxel_coordinates(mapping.transform.point(element.centre))
        axis = ("axial", "coronal", "sagittal").index(state.orientation)
        index = int(round(xyz[axis]))
        if not 0 <= index < dataset.shape[axis]:
            raise ValueError("This element is outside the image coverage")
        self.navigation.set_slice(cell_id, index, reason="locate segment element")
        self.changed()

    def element_destinations(self, cell_id):
        if not self.editable():
            raise ValueError("This case does not permit segmentation editing")
        _, _, source, _ = self.source(cell_id)
        return self.service.element_destinations(source)

    def change_elements(self, cell_id, snapshot, values, name=None, *, destination=None):
        if not self.editable():raise ValueError('This case does not permit segmentation editing')
        _, _, source, _ = self.source(cell_id)
        if name is not None:
            item, _ = self.service.label()
            if not any(a.target_dataset_id == source and a.label_values is None for a in item.image_associations):
                raise ValueError("Move elements from an all-label reference view, or adjust Associated series first")
        self.service.change_elements(snapshot, values, name, destination=destination, source_id=source)
        self.changed()

    def export(self, identity, path, *, binary=False, overwrite=False):
        if not isinstance(identity, tuple) or len(identity) != 2:
            raise ValueError("Select a segment to export")
        return self.service.export(identity[0], path,
            label_value=identity[1] if binary else None, overwrite=overwrite)

    def prepare_training_pair(self, cell_id, identity, *, binary=False):
        """Resolve and snapshot a reviewed scalar/mask pair on the GUI thread."""
        from dataclasses import replace
        from piriview.segmentation.training_export import TrainingPair
        from piriview.segmentation.editing import readonly
        if self.service.stroke is not None or self.service.contour_draft is not None:
            raise ValueError("Finish or cancel the segmentation preview before exporting")
        item, label = self.service.label(identity)
        _, _, source, dataset = self.source(cell_id)
        if not isinstance(dataset, LoadedImageDataset):
            raise ValueError("Select the associated CT/scalar image view to export a training pair")
        if label not in item.labels_for(source):
            raise ValueError("Select a segment associated with this image")
        mapping = self.service.mapping(item, source, self.imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError("Review image/segmentation alignment before exporting a pair")
        geometry = dataset.mpr_geometry
        affine = np.eye(4)
        affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
        affine[:3, 3] = geometry.origin
        transform = np.eye(4)
        transform[:3, :3] = np.asarray(mapping.transform.rotation).reshape(3, 3)
        transform[:3, 3] = mapping.transform.translation
        if (dataset.shape != item.values.shape or
                not np.allclose(affine, transform @ item.affine, rtol=0, atol=1e-4)):
            raise ValueError("Training export needs identical reviewed image/mask grids; no resampling was performed")
        # Coordinate re-expression only; no voxel reordering or resampling.
        affine = readonly(affine)
        mask = replace(item, affine=affine)
        return TrainingPair(readonly(dataset.volume.copy()), affine, mask,
                            label.value if binary else None)
