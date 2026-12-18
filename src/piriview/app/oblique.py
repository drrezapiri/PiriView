"""Draft MPR coordination. Each preview uses private Nav2 and shared source owners."""
from dataclasses import asdict

from piriview.app.controller import ViewerController
from piriview.imaging.oblique import build_stack, plane_geometry, require_volume
from piriview.imaging.spatial import plane_intersection
from piriview.imaging.oblique_planning import (source_basis, triad_axes, bounded_index,
    through_point, stepped_point, triad_angles, axes_at_angles, drag_axes, mapped_stack)
from piriview.navigation.models import CrosshairSelection, SliceTarget
from piriview.navigation.service import NavigationService
from piriview.rendering.overlays import LocatorOverlay


class ObliqueWorkspace:
    def __init__(self, controller, source_cell_id):
        self.main = controller
        nav = controller.navigation
        if not nav.is_cell_visible(source_cell_id):
            raise ValueError("Select a visible source cell")
        seed = nav.context(source_cell_id)
        if seed is None:
            raise ValueError("Assign a volume before opening oblique MPR")
        self.dataset_id = seed['dataset_id']
        self.dataset = controller.imaging.load_reference(self.dataset_id)
        require_volume(self.dataset)
        self._catalog_revision = controller.imaging.catalog_revision
        self._alignment_revision = controller.imaging.alignment_revision
        self._main_snapshot = nav.workspace_snapshot()
        self.source_cell_id = source_cell_id
        self.controller = ViewerController(NavigationService(3), controller.imaging, controller.preferences,
                                           segmentation=controller.segmentation)
        self._source_basis = source_basis(self.dataset.mpr_geometry)
        stored = nav.state(source_cell_id).oblique
        if stored is not None:
            pivot = stored.centre(nav.state(source_cell_id).orientation_indices['oblique'])
        else:
            frame = controller.viewport_frame(source_cell_id)
            pivot = frame.geometry.patient_point((frame.pixels.shape[0]-1)/2, (frame.pixels.shape[1]-1)/2)
        axes = triad_axes(self._source_basis, stored)
        for cell_id, (u, v) in enumerate(axes):
            stack = stored if stored is not None and cell_id == stored.base_axis else build_stack(
                self.dataset, pivot, u, v, step_mm=stored.step_mm if stored else None, base_axis=cell_id)
            index = bounded_index(stack, pivot)
            context = dict(seed, orientation_indices={})
            context.update(oblique=asdict(stack), orientation='oblique', slice=index,
                           orientation_indices={'oblique': index}, slice_count=stack.count)
            self.controller.navigation.assign_series(cell_id, seed['series_index'], context)
        self._set_pivot(pivot, stored.base_axis if stored else 0)
        self.controller.navigation.select_cell(stored.base_axis if stored else 0)

    @property
    def navigation(self):
        return self.controller.navigation

    @property
    def pivot(self):
        return self.navigation.crosshair().patient_point

    def _set_pivot(self, point, source_cell_id):
        # Translate each plane only along its normal. All three intersect the exact
        # point, including fractional voxel positions, without recentering the image.
        contexts = {}
        for i in range(3):
            old = self.navigation.state(i).oblique
            stack = through_point(self.dataset, old, point)
            index = bounded_index(stack, point)
            context = self.navigation.context(i)
            context.update(oblique=asdict(stack), slice=index, slice_count=stack.count,
                           orientation_indices={'oblique': index})
            contexts[i] = context
        self.navigation.apply_contexts(contexts, reason='draft shared pivot')
        targets = tuple(SliceTarget(i, 'oblique', self.navigation.state(i).slice_index,
                                    self.navigation.state(i).oblique.count) for i in range(3))
        self.navigation.move_to_patient_point(CrosshairSelection(source_cell_id, self.dataset_id, tuple(point)), targets)

    def frame(self, cell_id):
        return self.controller.viewport_frame(cell_id, max_dimension=384)

    def point_pixel(self, cell_id):
        row, col, _ = self.frame(cell_id).geometry.pixel_coordinates(self.pivot)
        return row, col

    def lines(self, cell_id):
        target = self.frame(cell_id)
        lines = []
        for i in range(3):
            if i == cell_id:
                continue
            state = self.navigation.state(i)
            source = plane_geometry(state.oblique, state.slice_index)
            line = plane_intersection(source, target.geometry, target.pixels.shape)
            if line:
                lines.append(LocatorOverlay(*line, ('axial', 'coronal', 'sagittal')[i], f'Plane {i+1}'))
        return tuple(lines)

    def pick(self, cell_id, row, column):
        frame = self.frame(cell_id)
        point = frame.geometry.patient_point(row, column)
        # Empty padding is never a new anatomical location.
        if self.main.imaging.nearest_slice(self.dataset_id, 'axial', point) is None:
            return False
        self._set_pivot(point, cell_id)
        return True

    def step(self, cell_id, delta):
        state = self.navigation.state(cell_id)
        index = min(state.oblique.count-1, max(0, state.slice_index+int(delta)))
        point = stepped_point(state.oblique, state.slice_index, index, self.pivot)
        self._set_pivot(point, cell_id)

    def _rebuild(self, axes, *, step_mm=None, keep_cell=None):
        contexts = {}
        pivot = self.pivot
        for i, (column, row) in enumerate(axes):
            old = self.navigation.state(i).oblique
            stack = build_stack(self.dataset, old.anchor if i == keep_cell else pivot, column, row,
                                step_mm=old.step_mm if step_mm is None else step_mm, base_axis=i)
            index = bounded_index(stack, pivot)
            context = self.navigation.context(i)
            context.update(oblique=asdict(stack), slice=index, slice_count=stack.count,
                           orientation_indices={'oblique': index})
            contexts[i] = context
        self.navigation.apply_contexts(contexts, reason='draft oblique planes')
        self._set_pivot(pivot, self.navigation.active_cell_id())

    def angles(self):
        return triad_angles([self.navigation.state(i).oblique for i in range(3)], self._source_basis)

    def set_angles(self, angles):
        self._rebuild(axes_at_angles(self._source_basis, angles))

    def set_step(self, step_mm):
        self._rebuild([(self.navigation.state(i).oblique.column, self.navigation.state(i).oblique.row) for i in range(3)], step_mm=step_mm)

    def drag_angle(self, cell_id, start_pixel, end_pixel):
        """Rotate the other two planes about this screen's normal and the pivot."""
        axes = drag_axes([self.navigation.state(i).oblique for i in range(3)], cell_id,
                         self.frame(cell_id).geometry, self.pivot, start_pixel, end_pixel)
        if axes is not None:
            self._rebuild(axes, keep_cell=cell_id)

    def commit(self, preview_cell_id, target_cell_id, *, rotate_linked=False):
        nav, imaging = self.main.navigation, self.main.imaging
        if (imaging.catalog_revision != self._catalog_revision or imaging.alignment_revision != self._alignment_revision
                or nav.workspace_snapshot() != self._main_snapshot):
            raise ValueError('The workspace changed while planning. Reopen Oblique MPR to use the latest state.')
        if not nav.is_cell_visible(target_cell_id):
            raise ValueError('Choose a visible destination cell')
        selected = self.navigation.state(preview_cell_id)
        draft = self.navigation.context(preview_cell_id)
        destination = nav.context(target_cell_id)
        context = destination if destination and destination['dataset_id'] == self.dataset_id else dict(draft)
        indices = dict(context.get('orientation_indices', {}))
        indices['oblique'] = selected.slice_index
        context.update(oblique=asdict(selected.oblique), orientation='oblique', slice=selected.slice_index,
                       orientation_indices=indices, slice_count=selected.oblique.count)
        changes = {target_cell_id: context}
        if rotate_linked:
            if destination is None or destination['dataset_id'] != self.dataset_id:
                raise ValueError('Assign the source series to the destination before linking its rotation.')
            candidates = nav.scroll_sync_candidates(target_cell_id)
            if not candidates:
                raise ValueError('Enable scrolling Sync and include the destination and peers before linking rotation.')
            centre = selected.oblique.centre(selected.slice_index)
            for i in candidates:
                peer = nav.context(i)
                mapping = (imaging.coordinate_transform(self.dataset_id, peer['dataset_id'])
                           if imaging.spatial_pair_basis(self.dataset_id, peer['dataset_id'], allow_committed_fusion=False) is not None else None)
                if mapping is None:
                    raise ValueError(f'View {i+1} has no valid coordinate relationship. Exclude it from Sync or apply to one cell.')
                stack = mapped_stack(imaging.load_reference(peer['dataset_id']), selected.oblique, centre, mapping)
                index = bounded_index(stack, mapping.point(centre))
                indices = dict(peer['orientation_indices'], oblique=index)
                peer.update(oblique=asdict(stack), orientation='oblique', slice=index, slice_count=stack.count,
                            orientation_indices=indices)
                changes[i] = peer
        self.main.apply_oblique_contexts(changes, target_cell_id)
        return tuple(changes)
