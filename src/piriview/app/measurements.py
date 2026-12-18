"""Bind measurement intentions to Nav2 and imaging, without a second state owner."""
import numpy as np
from piriview.core.events import ViewerEvent
from piriview.measurements.geometry import contains_points, clamp_translation, contains_annotation
from piriview.measurements.roi import boundary_points, control_points
from piriview.measurements.statistics import StatisticsService
from piriview.imaging.mpr import extract_plane
from piriview.imaging.oblique import plane_geometry
from piriview.measurements.models import MeasurementPlane, MeasurementTarget, MeasurementView, MeasurementDisplay, MeasurementFusion
from piriview.measurements.recall import recall_context
from piriview.measurements.projection import project_distances
from piriview.core.slab import SlabSettings
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.pet import is_pet_modality


class MeasurementController:
    def __init__(self, navigation, imaging, service, emit, assignment_context=None, derived_views=None, editable=None):
        self.navigation, self.imaging, self.service, self.emit = navigation, imaging, service, emit
        self.assignment_context = assignment_context
        self.derived_views = derived_views if derived_views is not None else {}
        self.editable = editable or (lambda: True)
        self.owner_scope = None
        self.statistics = StatisticsService(imaging)

    def changed(self):
        self.emit(ViewerEvent(topic="measurements_changed"))

    def target(self, cell_id):
        if cell_id is None or not self.navigation.is_cell_visible(cell_id):
            return None
        adapter = self.derived_views.get(cell_id)
        if adapter is not None:
            provider = getattr(adapter, 'measurement_target', None)
            return self._scoped(provider()) if provider else None
        state = self.navigation.state(cell_id)
        context = self.navigation.context(cell_id) or {}
        source = self.imaging.reference_id(context.get("dataset_id", ""))
        dataset = self.imaging.loaded_dataset(source)
        if not state.assigned or dataset is None:
            return None
        if state.orientation == "oblique":
            geometry = plane_geometry(state.oblique, state.slice_index)
            shape = state.oblique.shape
        else:
            image = extract_plane(dataset, state.orientation, state.slice_index)
            geometry, shape = image.geometry, image.pixels.shape[:2]
        if geometry is None:
            return None
        plane = MeasurementPlane.from_geometry(geometry, shape)
        stamp = (context.get("dataset_id"), state.orientation, state.slice_index, state.oblique,
                 self.imaging.catalog_revision, self.imaging.alignment_revision, self.navigation.view_transform(cell_id))
        recipe = self.imaging.fusion_descriptor(context.get("dataset_id", ""))
        fusion = MeasurementFusion(recipe.dataset_id, recipe.overlay_dataset_id, self.navigation.fusion_display(cell_id)) if recipe else None
        view = MeasurementView(state.orientation, state.slice_index, state.oblique if state.orientation == "oblique" else None,
                               MeasurementDisplay.from_context(context), fusion)
        return self._scoped(MeasurementTarget(cell_id, source, plane, stamp, self.editable(), view))

    def _scoped(self, target):
        if target is not None and self.owner_scope is not None:
            from dataclasses import replace
            owner=target.association
            compatible=bool(owner and (owner.namespace,owner.case_id,owner.owner_id)==self.owner_scope)
            return replace(target,allow_create=target.allow_create and compatible)
        return target

    def unavailable_reason(self, cell_id):
        target = self.target(cell_id)
        if target is None:
            return "Measurements require valid physical image geometry"
        return "Drag to draw; drag a shape, handle or label to edit. Polygon: click vertices, Enter/double-click closes. Escape cancels."

    def seed_radii(self, cell_id, radius_mm):
        target = self.target(cell_id)
        if target is None:
            return None
        return tuple(radius_mm / float(np.linalg.norm(step)) for step in (target.plane.row_step, target.plane.column_step))

    def overlays(self, cell_id, appearance=None, editing_id=None):
        return project_distances(self.service, self.target(cell_id), appearance, self.statistics, editing_id)

    def cancel_if_stale(self):
        draft = self.service.draft
        if draft and (self.navigation.active_cell_id() != draft.target.cell_id or self.target(draft.target.cell_id) != draft.target):
            self.cancel()

    def _point(self, target, row, column, *, label=False, unbounded=False):
        if not np.isfinite([row, column]).all() or (not unbounded and not all(
                -.5 <= v <= n - .5 for v, n in zip((row, column), target.plane.shape))):
            return None
        # Upright label/text boxes can extend beyond the rotated source grid.
        # Only existing display-anchor edits opt in; medical point creation and
        # ordinary geometry drags retain their source bounds and validation.
        point = target.plane.geometry.patient_point(float(row), float(column))
        if target.surface is not None and not label:
            try:physical=target.surface.world(np.asarray([point]))
            except ValueError:return None
            return point if contains_points(self.imaging.loaded_dataset(target.source_id),target.plane,physical,margin=0.) else None
        return point if label or contains_points(self.imaging.loaded_dataset(target.source_id), target.plane, (point,)) else None

    def begin(self, cell_id, row, column, annotation_id=None, endpoint=None, label_anchor=None, create=True, kind="distance"):
        target = self.target(cell_id)
        if target is None:
            return
        if not target.editable:return
        item = self.service.get(annotation_id)
        point = (control_points(item)[endpoint] if item and type(endpoint) is int and 0 <= endpoint < len(control_points(item)) else
                 self._point(target, row, column, label=item is not None,
                             unbounded=item is not None and (endpoint == "label" or item.kind == "text")))
        if point is None:
            return
        if annotation_id is None and (not create or not target.editable or not target.allow_create):
            self.select(cell_id, None)
            return
        if annotation_id is None and kind not in target.supported_tools:return
        anchor = target.plane.geometry.patient_point(*label_anchor) if label_anchor is not None else None
        self.service.begin(target, point, annotation_id, endpoint, anchor, kind)
        self.changed()

    def move(self, cell_id, row, column, *, finish=False):
        self.cancel_if_stale()
        draft = self.service.draft
        if draft is None or cell_id != draft.target.cell_id:
            return
        point = self._point(draft.target, row, column, label=draft.endpoint in ("label", "body"),
                            unbounded=draft.endpoint == "label" or bool(draft.original and draft.original.kind == "text"))
        if point is not None and draft.endpoint == "body":
            delta = (np.asarray(point)-draft.start_point if draft.target.surface is not None else clamp_translation(self.imaging.loaded_dataset(draft.target.source_id), draft.target.plane,
                                      boundary_points(draft.original, self.imaging.loaded_dataset(draft.target.source_id), draft.target.plane),
                                      np.asarray(point)-draft.start_point))
            point = tuple(a+b for a, b in zip(draft.start_point, delta))
        if point is not None:
            self.service.move(point)
        if finish and point is not None:
            return self.finish(cell_id)
        if finish:
            self.service.cancel()
        self.changed()

    def finish(self, cell_id):
        self.cancel_if_stale()
        draft = self.service.draft
        if draft is None or draft.target.cell_id != cell_id:
            return
        if draft.kind in ("magnetic", "smart") and (draft.original is None or draft.endpoint == "addition") and not draft.ready:
            return draft.invalid_reason or "Close and review the assisted ROI before applying"
        item = self.service.candidate()
        if item is not None and contains_annotation(self.imaging.loaded_dataset(item.source_id), item):
            self.service.finish()
        else:
            self.service.cancel()
            self.changed()
            return draft.invalid_reason or "Measurement was not changed: draw a nonzero shape entirely inside the source image"
        self.changed()

    def assistance_request(self, cell_id, row, column, options, kind, action):
        self.cancel_if_stale()
        target = self.target(cell_id)
        if target is None:
            raise ValueError("Assisted ROI requires valid physical image geometry")
        if kind not in target.supported_tools:raise ValueError('This tool is unavailable on the selected sampling surface')
        dataset = self.imaging.load_reference(target.source_id)
        if not isinstance(dataset, LoadedImageDataset):
            raise ValueError("Assisted ROI requires an original scalar image")
        if not np.isfinite([row, column]).all():
            raise ValueError("Invalid ROI seed or anchor")
        point = self._point(target, round(row), round(column))
        if point is None:
            raise ValueError("Place the seed or anchor inside the source image")
        view, display = target.view, target.view.display
        window = None
        if kind == "magnetic" and options.magnetic_guidance == "window":
            if is_pet_modality(dataset.modality):
                window = display.pet_min, display.pet_max
            elif display.window_center is not None:
                window = display.window_center-display.window_width/2, display.window_center+display.window_width/2
            if window is None or None in window:
                raise ValueError("This source has no display range for window guidance")
        if not target.editable or not target.allow_create:raise ValueError('This plane is unavailable for new ROI guidance')
        adapter = self.derived_views.get(cell_id)
        pixels = (adapter.measurement_pixels() if adapter is not None else
                  self.imaging.slab_plane(target.source_id, view.orientation, view.slice_index,
                  SlabSettings(display.slab_mode, display.slab_thickness_mm), view.oblique).plane.pixels)
        request = self.service.assistance_request(target, point, pixels, options, kind, action, window)
        self.changed()
        return request

    def accept_assistance(self, request, result=None, error=""):
        self.cancel_if_stale()
        if self.service.accept_assistance(request, result, error):
            self.changed()

    def polygon_vertex(self, cell_id, row, column):
        self.cancel_if_stale()
        draft = self.service.draft
        if draft and draft.target.cell_id == cell_id and draft.kind == "polygon" and draft.endpoint == "path":
            point = self._point(draft.target, row, column)
            if point is not None:
                self.service.add_vertex(point)
                self.changed()
        else:
            self.begin(cell_id, row, column, kind="polygon")

    def remove_vertex(self):
        self.service.remove_vertex()
        self.changed()

    def reorder_selected(self, cell_id, direction):
        item = self.service.get(self.service.selected_id)
        if item:
            self.service.reorder(item.annotation_id, direction)
            self.changed()

    def select(self, cell_id, annotation_id):
        item = self.service.get(annotation_id)
        if annotation_id is not None and item is None:
            return
        self.service.cancel()
        self.service.select(annotation_id)
        self.changed()

    def recall(self, cell_id, annotation_id):
        item = self.service.get(annotation_id)
        context = self.navigation.context(cell_id) if self.navigation.is_cell_visible(cell_id) else None
        if item is None or not self.navigation.is_cell_visible(cell_id):
            raise ValueError("Select a visible cell and an existing measurement")
        adapter = self.derived_views.get(cell_id)
        recall = getattr(adapter, 'recall_measurement', None)
        if recall is not None:
            recall(item)
            return
        if getattr(item,'surface',None) is not None:raise ValueError('Use Vascular Measurements to show this saved CPR surface')
        fusion = item.view.fusion if item.view else None
        if fusion:
            descriptor = self.imaging.fusion_descriptor(fusion.dataset_id)
            if descriptor is None or (descriptor.base_dataset_id, descriptor.overlay_dataset_id) != (item.source_id, fusion.overlay_source_id):
                raise ValueError("The measurement's original fusion series is unavailable")
        desired = fusion.dataset_id if fusion else item.source_id
        if (fusion and (context or {}).get("dataset_id") != desired or
                not context or self.imaging.reference_id(context.get("dataset_id", "")) != item.source_id):
            if self.assignment_context is None:
                raise ValueError("Measurement source assignment is unavailable")
            context = self.assignment_context(desired)
        # Build and validate before the single Nav2 transaction. Do not call
        # linked scrolling or import another cell's display configuration.
        restored = recall_context(self.imaging.load_reference(item.source_id), item, context)
        self.service.cancel()
        self.navigation.apply_contexts({cell_id: restored}, reason="recall measurement")
        self.service.select(annotation_id)
        self.emit(ViewerEvent(topic="navigation_changed", cell_id=cell_id, payload={"changed_cells": (cell_id,)}))

    def edit_text(self, cell_id, original, name, note, target):
        if not self.editable():raise ValueError("This case is read-only")
        if (self.target(cell_id) != target or self.service.get(original.annotation_id) != original
                or self.navigation.active_cell_id() != cell_id):
            raise ValueError("Measurement or view changed; reopen its text editor")
        self.service.edit_text(original.annotation_id, name, note)
        self.changed()

    def delete_selected(self, cell_id):
        if not self.editable():return
        item = self.service.get(self.service.selected_id)
        if item:
            self.service.delete(item.annotation_id)
            self.changed()

    def cancel(self):
        self.service.cancel()
        self.changed()

    def undo(self):
        if not self.editable():return
        self.service.undo()
        self.changed()

    def redo(self):
        if not self.editable():return
        self.service.redo()
        self.changed()
