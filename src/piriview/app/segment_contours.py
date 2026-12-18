"""Resolve magnetic contour intentions through explicit cell and mask geometry."""
from dataclasses import replace
import numpy as np
from piriview.imaging.mpr import extract_plane
from piriview.segmentation.editing import native_slice
from piriview.segmentation.contours import (
    ContourDraft, ContourRequest, KeyContour, InterpolationRequest,
    plane_shape_spacing, key_mask, MAX_POINTS,
)


class ContourControllerMixin:
    def contours_changed(self):
        from piriview.core.events import ViewerEvent
        self.emit(ViewerEvent(topic="segment_contours_changed"))

    def contour_context(self, cell_id):
        target = self.target(cell_id)
        self.threshold_units(cell_id)  # refuse source-less masks
        item, label = self.service.label()
        if label.locked or not label.visible:
            raise ValueError("Show and unlock the selected segment to draw contours")
        if target.footprint is not None:
            keys=[k for k in label.key_contours if k.plane is not None and k.plane.same_plane(target.footprint)]
            index=keys[0].index if keys else max((k.index for k in label.key_contours if k.plane is not None),default=-1)+1
            return target,item,label,-1,index
        axis, index = native_slice(item, target.source_plane)
        plane_shape_spacing(item.values.shape, item.affine, 2-axis)
        return target, item, label, 2-axis, index

    @staticmethod
    def _key_to_display(target, item, key, points):
        if key.plane is not None:
            return tuple(tuple(target.source_plane.pixel_coordinates(key.plane.geometry.patient_point(*p))[:2]) for p in points)
        axes = [a for a in range(3) if a != key.axis]
        result = []
        for point in points:
            zyx = np.zeros(3)
            zyx[key.axis] = key.index
            zyx[axes] = point
            physical = item.affine[:3, :3] @ zyx[::-1] + item.affine[:3, 3]
            result.append(tuple(target.source_plane.pixel_coordinates(physical)[:2]))
        return tuple(result)

    def begin_contour(self, cell_id, options, *, edit=False):
        if cell_id != self.navigation.active_cell_id():
            raise ValueError("Select the drawing cell first")
        target, item, label, axis, index = self.contour_context(cell_id)
        anchors, paths = (), ()
        if edit:
            key = next((k for k in label.key_contours if (k.axis, k.index) == (axis, index)), None)
            if key is None:
                raise ValueError("Recall a saved key slice before editing its anchors")
            options = key.options
            anchors = self._key_to_display(target, item, key, key.anchors)
            paths = (self._key_to_display(target, item, key, key.points),)
            if target.footprint is not None:
                for points in (anchors,*paths):
                    if np.any(np.array(points)<-.5) or np.any(np.array(points)>np.array(target.shape)-.5):
                        raise ValueError('Increase the orthogonal FOV to include the captured key before editing')
        self.service.set_contour_draft(ContourDraft(target, options, anchors, paths, editing=edit,starting_revision=self.service.revision))
        self.contours_changed()

    def contour_request(self, cell_id, point, action):
        draft = self.service.contour_draft
        if draft is None or cell_id != draft.target.cell_id or self.cancel_if_stale():
            raise ValueError("Start drawing on the active native slice")
        if action == "close" and len(draft.anchors) < 3:
            raise ValueError("Place at least three anchors before closing")
        _, _, _, dataset = self.source(cell_id)
        state = self.navigation.state(cell_id)
        pixels = draft.target.pixels if draft.target.footprint is not None else extract_plane(dataset, state.orientation, state.slice_index).pixels
        draft = replace(draft)
        self.service.set_contour_draft(draft)
        return ContourRequest(draft, pixels, point, action)

    def accept_contour(self, request, result):
        if self.service.contour_draft is not request.draft or self.cancel_if_stale():
            return False
        draft = request.draft
        if request.action == "hover":
            self.service.set_contour_draft(replace(draft, guide=result.guide, hover=result.paths[0]))
        elif request.action in ("close", "edit"):
            target, item, _, axis, index = self.contour_context(draft.target.cell_id)
            def native(points):
                points = tuple(points)
                if len(points) > MAX_POINTS:
                    raise ValueError("Contour is too complex; use fewer anchors")
                inverse = np.linalg.inv(item.affine)
                axes = [a for a in range(3) if a != axis]
                xyz = np.array([target.source_plane.patient_point(*p) for p in points])
                xyz = xyz @ inverse[:3, :3].T + inverse[:3, 3]
                return tuple(tuple(float(x) for x in p) for p in xyz[:, ::-1][:, axes])
            from piriview.core.guidance import compress
            points = compress([p for path in result.paths for p in path[:-1]], closed=True)
            options = draft.options
            if target.footprint is not None:
                key=KeyContour(-1,index,tuple(points),tuple(result.anchors),options.edge_attraction,
                    options.smoothing_mm,options.search_margin_mm,target.footprint)
                shape=target.shape
            else:
                key = KeyContour(axis, index, native(points), native(result.anchors),
                                 options.edge_attraction, options.smoothing_mm, options.search_margin_mm)
                shape, _ = plane_shape_spacing(item.values.shape, item.affine, axis)
            key_mask(key, shape)
            self.service.set_key_contour(key)
        else:
            self.service.set_contour_draft(replace(draft, anchors=result.anchors, paths=result.paths,
                                                   guide=result.guide, hover=()))
        self.contours_changed()
        return True

    def move_contour_anchor(self, cell_id, index, point):
        draft = self.service.contour_draft
        if draft is None or not draft.editing or self.cancel_if_stale() or cell_id != draft.target.cell_id:
            raise ValueError("Start editing the current key first")
        from piriview.core.guidance import pixel
        anchors = list(draft.anchors)
        anchors[index] = pixel(point, draft.target.shape)
        self.service.set_contour_draft(replace(draft, anchors=tuple(anchors), hover=()))
        self.contours_changed()

    def remove_contour_anchor(self):
        draft = self.service.contour_draft
        if draft is not None and not draft.editing and draft.anchors:
            self.service.set_contour_draft(replace(draft, anchors=draft.anchors[:-1],
                                                   paths=draft.paths[:-1], hover=()))
            self.contours_changed()

    def delete_contour_key(self, cell_id):
        _, _, _, axis, index = self.contour_context(cell_id)
        self.service.set_key_contour(None, axis=axis, index=index)
        self.changed()

    def contour_keys(self, cell_id):
        target, item, label, axis, index = self.contour_context(cell_id)
        if target.footprint is not None:
            return tuple(k for k in label.key_contours if k.plane is not None and k.plane.same_plane(target.footprint)),index
        return tuple(k for k in label.key_contours if k.axis == axis), index

    def contour_overlays(self, cell_id):
        try:
            target, item, label, axis, index = self.contour_context(cell_id)
        except (ValueError, KeyError):
            return ()
        overlays = []
        draft = self.service.contour_draft
        if draft is not None and draft.target == target:
            path = tuple(p for part in draft.paths for p in part)
            if draft.editing:
                path = (*draft.anchors, draft.anchors[0])
            overlays.append(((*path, *draft.hover), draft.anchors, False, "draft"))
        else:
            for key in label.key_contours:
                if (key.axis, key.index) == (axis, index):
                    overlays.append((self._key_to_display(target, item, key, key.points),
                                     self._key_to_display(target, item, key, key.anchors), True, "key"))
        return tuple(overlays)

    def recall_contour_key(self, cell_id, index):
        target, item, _, axis, _ = self.contour_context(cell_id)
        if target.footprint is not None:raise ValueError('Physical keys have no native slice index; navigate back to their captured orthogonal plane')
        keys, _ = self.contour_keys(cell_id)
        key = next((k for k in keys if k.index == index), None)
        if key is None:
            raise ValueError("The key no longer exists")
        # Map a key's native-mask point to original source coordinates. Never
        # assume source and mask slice indices are interchangeable.
        xyz = np.zeros(3)
        xyz[2-axis] = index
        physical = item.affine[:3, :3] @ xyz + item.affine[:3, 3]
        mapping = self.service.mapping(item, target.source_id, self.imaging.image_coordinate_mapping)
        physical = mapping.transform.point(physical)
        state, _, _, dataset = self.source(cell_id)
        source_xyz = dataset.mpr_geometry.voxel_coordinates(physical)
        source_axis = {"axial": 0, "coronal": 1, "sagittal": 2}[state.orientation]
        coordinate = source_xyz[source_axis]
        index = int(round(coordinate))
        if abs(coordinate-index) > 1e-4 or not 0 <= index < dataset.shape[source_axis]:
            raise ValueError("This key is between or outside source slices; recall it from its matching reference")
        return index

    def prepare_interpolation(self, cell_id, operation, *, refinement=None):
        from .segmentation import EffectJob
        from piriview.segmentation.refinement import RefinementOptions
        refinement = RefinementOptions() if refinement is None else refinement
        target, item, label, axis, _ = self.contour_context(cell_id)
        if self.navigation.active_cell_id() != cell_id:
            raise ValueError("Select the interpolation cell first")
        if self.service.contour_draft is not None:
            raise ValueError("Close or cancel the unfinished contour first")
        if target.footprint is not None:
            keys,_=self.contour_keys(cell_id)
            if len(keys)!=1:raise ValueError('Draw a key on the current physical plane first; unrelated planes cannot be interpolated')
            if operation not in ('add','remove','replace'):raise ValueError('Choose Add, Remove or Replace')
            original=keys[0]
            key=replace(original,points=self._key_to_display(target,item,original,original.points),
                anchors=self._key_to_display(target,item,original,original.anchors),plane=target.footprint)
            from piriview.segmentation.contours import validate_keys
            validate_keys((key,),item.values.shape)
            draft=self.service.reserve_effect(target,erase=operation=='remove',description='Apply physical contour key')
            from piriview.segmentation.plane_editing import PlaneOperation
            request=PlaneOperation(item,label.value,target.footprint,key,'contour',np.isfinite(target.pixels),
                self._effect_locks(item),draft.cancel_event,
                self.service.HISTORY_BYTES,operation)
            return EffectJob(draft,self.service.revision,request)
        keys = tuple(k for k in label.key_contours if k.axis == axis)
        if not keys:
            raise ValueError("Draw and close a key contour first")
        draft = self.service.reserve_effect(target, erase=operation == "remove", description="Magnetic interpolation")
        try:
            image = matrix = None
            if refinement.enabled:
                _, _, source, dataset = self.source(cell_id)
                image, matrix = self.effect_source_snapshot(item, source, dataset)
            request = InterpolationRequest(item, label.value, keys, axis, operation,
                self._effect_locks(item),
                draft.cancel_event, self.service.HISTORY_BYTES, refinement, image, matrix)
            return EffectJob(draft, self.service.revision, request)
        except Exception:
            self.service.cancel_stroke()
            raise
