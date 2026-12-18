from __future__ import annotations

from dataclasses import asdict
from copy import deepcopy

import math
from dataclasses import replace
from typing import Any, Mapping, Optional

from .core import Nav2CellState, Nav2NavigationCore
from .models import CrosshairSelection, DatasetSliceTarget, ScrollSyncState, SliceTarget
from piriview.core.display import PetDisplay
from piriview.core.slab import SlabSettings
from piriview.core.fusion import FusionDisplay
from piriview.core.view_transform import ViewTransform


class NavigationService:
    """Small public API around the Nav2 navigation authority."""

    def __init__(self, cell_count: int = 4):
        self._core = Nav2NavigationCore(cell_count=cell_count)
        self._presentations = {}
        self._presentation_id = "viewer"
        self.presentation_generation = 0

    def switch_presentation(self, identity: str) -> None:
        """Suspend only Nav2 view state; images and annotations remain shared.

        Inactive cores are suspended, never independently driven.
        Standard and Vascular intentionally share the default viewer presentation.
        """
        if identity not in ("viewer", "lung"):
            raise ValueError("Unknown navigation presentation")
        if identity == self._presentation_id:
            return
        target = self._presentations.pop(identity, None)
        if target is None:
            target = Nav2NavigationCore(cell_count=self.cell_count)
        self._presentations[self._presentation_id] = self._core
        self._core = target
        self._presentation_id = identity

    @property
    def presentation_id(self):
        return self._presentation_id

    def presentation_snapshots(self):
        """Capture all configured domains without switching the active view."""
        result = {self._presentation_id: self.workspace_snapshot()}
        for identity, core in self._presentations.items():
            view = NavigationService(self.cell_count)
            view._core = core
            result[identity] = view.workspace_snapshot()
        return deepcopy(result)

    @classmethod
    def from_presentations(cls, snapshots, active, cell_count=4):
        if (not isinstance(snapshots, dict) or not set(snapshots) <= {"viewer", "lung"}
                or active not in snapshots):
            raise ValueError("Invalid navigation presentations")
        views = {key: cls.from_workspace(value, cell_count) for key, value in snapshots.items()}
        result = views.pop(active)
        result._presentation_id = active
        result._presentations = {key: view._core for key, view in views.items()}
        return result

    def stage_series_removal(self, removed, order):
        staged = deepcopy(self)
        for core in (staged._core, *staged._presentations.values()):
            for cell in range(core.cell_count):
                state = core.cell(cell)
                context = state.render_context
                if context:
                    identity = context.get('dataset_id')
                    if identity in removed:
                        core.clear_cell(cell, reason='Series removed')
                    elif identity in order:
                        state.series_index = context['series_index'] = order[identity]
        return staged

    def publish_series_removal(self, staged):
        self._core, self._presentations = staged._core, staged._presentations

    def discard_inactive_presentations(self):
        """Invalidate suspended views when the source/case owner is replaced."""
        self._presentations.clear()
        self._presentation_id = "viewer"
        self.presentation_generation += 1

    def reset(self) -> None:
        """Restore startup navigation, including hidden cells and all tool state."""
        self._core = Nav2NavigationCore(cell_count=self.cell_count)
        self.discard_inactive_presentations()

    @property
    def cell_count(self) -> int:
        return self._core.cell_count

    def active_cell_id(self) -> Optional[int]:
        value = self._core.nav2_active_cell_id
        return None if value is None else int(value)

    def select_cell(self, cell_id: int, reason: str = "UI selection") -> Nav2CellState:
        self._visible_cell(cell_id)
        return self._core.select_cell(cell_id, reason=reason)

    def visible_cell_ids(self) -> tuple[int, ...]:
        return self._core.visible_cell_ids

    def is_cell_visible(self, cell_id: int) -> bool:
        return type(cell_id) is int and cell_id in self._core.visible_cell_ids

    def set_visible_cells(self, cell_ids: tuple[int, ...]) -> None:
        """Publish workspace eligibility without changing any cell payload.

        The UI owns layout shape; Nav2 owns its explicit navigation boundary.
        Hidden membership and the selected patient point survive layout changes.
        """
        visible = tuple(cell_ids)
        if not visible:
            raise ValueError("A workspace must show at least one viewport")
        for cell_id in visible:
            self._existing_cell(cell_id)
        if len(set(visible)) != len(visible):
            raise ValueError("Visible viewport cells must be unique")
        self._core.visible_cell_ids = visible
        if self.active_cell_id() not in visible:
            # Selection fallback must not rewrite a stored cell's context/reason.
            self._core.nav2_active_cell_id = visible[0]
            self._core.locator_source_cell_id = None
        if self._core.locator_source_cell_id not in visible:
            active = self.active_cell_id()
            self._core.locator_source_cell_id = (
                active if active is not None and self._core.cell(active).assigned else None
            )

    def state(self, cell_id: int) -> Nav2CellState:
        return self._core.cell(cell_id)

    def context(self, cell_id: int) -> Optional[dict[str, Any]]:
        return self._core.context_copy(cell_id)

    def update_source_modality(self, source_id, modality):
        """Reflect a reviewed classification in assigned and suspended source views."""
        for core in (self._core, *self._presentations.values()):
            for cell_id in range(core.cell_count):
                context = core.context_copy(cell_id)
                if context and context.get("dataset_id") == source_id and context.get("modality") != modality:
                    context["modality"] = modality
                    core.update_cell_from_context(cell_id, context, reason="reviewed source modality")

    def assign_series(
        self,
        cell_id: int,
        series_index: int,
        context: Optional[Mapping[str, Any]] = None,
        reason: str = "series assignment",
    ) -> Nav2CellState:
        return self._core.assign_series(
            cell_id,
            series_index,
            context=dict(context) if context is not None else None,
            reason=reason,
        )

    def clear_cell(self, cell_id: int, reason: str = "cell cleared") -> None:
        self._core.clear_cell(cell_id, reason=reason)

    def set_slice(self, cell_id: int, slice_index: int, reason: str = "slice") -> None:
        self._core.set_slice(cell_id, slice_index, reason=reason)

    def scroll_sync(self) -> ScrollSyncState:
        return self._core.scroll_sync

    def set_scroll_sync_enabled(self, enabled: bool) -> None:
        self._core.scroll_sync = replace(self._core.scroll_sync, enabled=bool(enabled))

    def set_scroll_sync_member(self, cell_id: int, included: bool) -> None:
        state = self._existing_cell(cell_id)
        if included:
            if not state.assigned or not (state.context_copy() or {}).get("dataset_id"):
                raise ValueError("Assign a series before including a viewport in Sync")
            members = tuple(sorted(set(self._core.scroll_sync.cell_ids) | {cell_id}))
            self._core.scroll_sync = replace(self._core.scroll_sync, cell_ids=members)
        else:
            self._core.remove_scroll_sync_member(cell_id)

    def reset_scroll_sync(self) -> None:
        self._core.scroll_sync = ScrollSyncState()

    def scroll_sync_targets(self, source_cell_id: int) -> tuple[int, ...]:
        """Exact same-dataset peers; cross-dataset mapping is supplied by imaging."""
        candidates = self.scroll_sync_candidates(source_cell_id)
        return tuple(self._core.same_dataset_same_orientation_targets(source_cell_id, candidates))

    def scroll_sync_candidates(self, source_cell_id: int) -> tuple[int, ...]:
        """Explicit visible participants; no modality or geometry decisions here."""
        self._existing_cell(source_cell_id)
        sync = self._core.scroll_sync
        if (not sync.enabled or source_cell_id not in sync.cell_ids
                or not self.is_cell_visible(source_cell_id)):
            return ()
        return tuple(cell_id for cell_id in sync.cell_ids
                     if cell_id != source_cell_id and self.is_cell_visible(cell_id)
                     and self._core.cell(cell_id).assigned)

    def navigate_slice(
        self, source: SliceTarget, *, mapped_targets: tuple[DatasetSliceTarget, ...] = (), excluded_cells: tuple[int, ...] = (),
    ) -> tuple[int, ...]:
        """Move a source and eligible sync peers before the caller emits any event.

        Imaging supplies valid bounds and any cross-dataset indices. Validate
        every mapped identity, orientation and membership before the first write.
        Exact peers retain their index rule; point navigation never enters here.
        """
        state = self._visible_cell(source.cell_id)
        if not state.assigned or not (state.context_copy() or {}).get("dataset_id"):
            raise ValueError("Cannot navigate an unassigned dataset")
        if isinstance(source, DatasetSliceTarget) and source.dataset_id != (state.context_copy() or {}).get("dataset_id"):
            raise ValueError("Source dataset changed after slice mapping")
        if source.orientation != state.orientation:
            raise ValueError("Slice navigation must preserve the source orientation")
        if (type(source.slice_count) is not int or type(source.slice_index) is not int
                or source.slice_count < 1 or not 0 <= source.slice_index < source.slice_count):
            raise ValueError("Slice navigation requires a bounded integer index")
        targets = [source, *(SliceTarget(cell_id, source.orientation, source.slice_index, source.slice_count)
                            for cell_id in self.scroll_sync_targets(source.cell_id) if cell_id not in excluded_cells)]
        if mapped_targets and not isinstance(source, DatasetSliceTarget):
            raise ValueError("Spatial sync requires an explicit source dataset identity")
        candidates = self.scroll_sync_candidates(source.cell_id)
        seen = {target.cell_id for target in targets}
        for target in mapped_targets:
            peer = self._visible_cell(target.cell_id)
            if target.cell_id in seen or target.cell_id not in candidates:
                raise ValueError("Mapped targets must be unique participating visible peers")
            oblique_mapping = "oblique" in (source.orientation, target.orientation)
            if (not target.dataset_id or target.dataset_id == source.dataset_id and not oblique_mapping
                    or target.dataset_id != (peer.context_copy() or {}).get("dataset_id")):
                raise ValueError("Mapped target dataset changed or is not a different dataset")
            if (target.orientation != source.orientation and not oblique_mapping) or target.orientation != peer.orientation:
                raise ValueError("Spatial scrolling must preserve matching viewport orientations")
            if (type(target.slice_count) is not int or type(target.slice_index) is not int
                    or target.slice_count < 1 or not 0 <= target.slice_index < target.slice_count):
                raise ValueError("Mapped target requires a bounded integer index")
            seen.add(target.cell_id)
            targets.append(target)
        moved = []
        for target in targets:
            cell_id = target.cell_id
            changed = self._core.cell(cell_id).slice_index != target.slice_index
            if changed:
                moved.append(cell_id)
            if changed or cell_id == source.cell_id:
                self._core.set_slice(cell_id, target.slice_index, reason="slice navigation")
        # The hovered source, not the last updated peer, drives visual locators.
        self._core.locator_source_cell_id = source.cell_id
        return tuple(moved)

    def _existing_cell(self, cell_id: int) -> Nav2CellState:
        if type(cell_id) is not int or not 0 <= cell_id < self.cell_count:
            raise ValueError("Navigation needs an existing viewport cell")
        return self._core.cell(cell_id)

    def _visible_cell(self, cell_id: int) -> Nav2CellState:
        state = self._existing_cell(cell_id)
        if not self.is_cell_visible(cell_id):
            raise ValueError("Navigation requires a visible viewport")
        return state

    def set_window_level(
        self,
        cell_id: int,
        center: float,
        width: float,
        reason: str = "window/level",
        *,
        minimum_width: float = 1.,
    ) -> Nav2CellState:
        """Set display W/L on one assigned cell and no other cell."""

        state = self._core.cell(cell_id)
        if not state.assigned or state.series_index is None:
            raise ValueError("Cannot set window/level on an empty viewport")

        center_value = float(center)
        width_value = float(width)
        if not math.isfinite(center_value) or not math.isfinite(width_value):
            raise ValueError("Window/level values must be finite")
        if not math.isfinite(minimum_width) or minimum_width <= 0:
            raise ValueError('Window minimum must be finite and positive')
        width_value = max(minimum_width, width_value)

        context = self._core.context_copy(cell_id)
        if not isinstance(context, dict):
            raise ValueError("Assigned viewport has no navigation context")

        context["window_center"] = center_value
        context["window_width"] = width_value
        return self._core.update_cell_from_context(
            cell_id,
            context,
            reason=reason,
        )

    def slab_settings(self, cell_id: int) -> SlabSettings:
        return self._existing_cell(cell_id).slab

    def view_transform(self, cell_id: int) -> ViewTransform:
        state = self._existing_cell(cell_id)
        return ViewTransform(state.zoom, state.pan, self.display_rotation(cell_id))

    def display_rotation_identity(self, cell_id):
        context = self.context(cell_id) or {}
        # Slice changes are content updates within this same view.
        import json
        orientation=context.get("orientation")
        return json.dumps((context.get("dataset_id"), orientation,
                           context.get("oblique") if orientation == "oblique" else None),
                          sort_keys=True, separators=(",", ":"))

    def display_rotation(self, cell_id, identity=None):
        return self._existing_cell(cell_id).display_rotations.get(identity or self.display_rotation_identity(cell_id), 0.)

    def set_display_rotation(self, cell_id, angle, identity=None):
        state = self._visible_cell(cell_id)

        angle = ViewTransform(rotation_deg=angle).rotation_deg
        identity = identity or self.display_rotation_identity(cell_id)
        values = dict(state.display_rotations)
        if values.get(identity, 0.) == angle: return False
        if angle: values[identity] = angle
        else: values.pop(identity, None)
        if len(values) > 2048: raise ValueError("Saved view rotation limit reached")
        state.display_rotations = values
        return True

    def change_view(self, cell_id: int, action: str, x=0., y=0., steps=0.) -> None:
        current = self.view_transform(cell_id)
        if action in ("rotate", "rotate_set"):
            self.set_display_rotation(cell_id, x + (current.rotation_deg if action == "rotate" else 0.))
            return
        if action == "zoom":
            target = current.zoomed(steps, (x, y))
        elif action == "pan":
            target = current.panned(x, y)
        elif action == "fit":
            target = ViewTransform((x or 1.) if current.rotation_deg else 1., rotation_deg=current.rotation_deg)
        else:
            raise ValueError("Unknown view action")
        self.set_view_transform(cell_id, target)

    def set_view_transform(self, cell_id: int, transform: ViewTransform) -> None:
        state = self._visible_cell(cell_id)
        context = state.context_copy()
        if not state.assigned or not context:
            raise ValueError("Zoom/pan requires an assigned viewport")
        if not isinstance(transform, ViewTransform):
            raise TypeError("Expected a validated view transform")
        self.set_display_rotation(cell_id, transform.rotation_deg)
        context = self.context(cell_id)
        context.update(zoom=transform.zoom, pan=transform.pan)
        self._core.update_cell_from_context(cell_id, context, reason="view transform")

    def set_slab_settings(self, cell_id: int, settings: SlabSettings) -> None:
        state = self._visible_cell(cell_id)
        context = state.context_copy()
        if not state.assigned or not context or not context.get("dataset_id"):
            raise ValueError("Slab requires an assigned viewport")
        if not isinstance(settings, SlabSettings):
            raise TypeError("Slab settings must be typed and validated")
        context.update(slab_mode=settings.mode.value, slab_thickness_mm=settings.thickness_mm)
        self._core.update_cell_from_context(cell_id, context, reason="slab display")

    def fusion_display(self, cell_id: int) -> FusionDisplay:
        return self._existing_cell(cell_id).fusion

    def set_fusion_display(self, cell_id: int, display: FusionDisplay) -> None:
        state = self._visible_cell(cell_id)
        context = state.context_copy()
        if not context or context.get("series_kind") != "fusion":
            raise ValueError("Fusion display requires an assigned fused series")
        if not isinstance(display, FusionDisplay):
            raise TypeError("Expected validated fusion display")
        context["fusion_display"] = asdict(display)
        self._core.update_cell_from_context(cell_id, context, reason="fusion display")

    def pet_display(self, cell_id: int) -> PetDisplay | None:
        state = self._existing_cell(cell_id)
        if not state.assigned or state.pet_min is None or state.pet_max is None:
            return None
        try:
            return PetDisplay(state.pet_min, state.pet_max, state.pet_colormap)
        except ValueError:
            return None

    def set_pet_display(self, cell_id: int, display: PetDisplay) -> None:
        state = self._visible_cell(cell_id)
        context = state.context_copy()
        if not context or (str(context.get("modality", "")).upper() not in {"PT", "PET"} and context.get("series_kind") != "fusion"):
            raise ValueError("PET display requires an assigned PET viewport")
        context.update(pet_min=display.minimum, pet_max=display.maximum, pet_colormap=display.colormap.value)
        self._core.update_cell_from_context(cell_id, context, reason="PET display")

    def set_orientation(
        self,
        cell_id: int,
        orientation: str,
        reason: str = "orientation",
        *,
        slice_count: Optional[int] = None,
    ) -> None:
        """Switch exactly one cell, remembering and bounding each plane's index.

        The imaging caller supplies plane bounds; Nav2 owns the selected index.
        A first visit starts in the middle. W/L and all other cells are preserved.
        """
        if slice_count is None:
            self._core.set_orientation(cell_id, orientation, reason=reason)
            return
        orientation = str(orientation).strip().lower()
        if orientation not in {"axial", "coronal", "sagittal", "oblique"}:
            raise ValueError(f"Unsupported MPR orientation: {orientation}")
        count = int(slice_count)
        if count < 1:
            raise ValueError("Orientation must contain at least one plane")
        context = self._core.context_copy(cell_id)
        if context is None:
            raise ValueError("Cannot change orientation on an empty viewport")
        state = self._core.cell(cell_id)
        indices = dict(state.orientation_indices)
        if state.slice_index is not None:
            indices[state.orientation] = int(state.slice_index)
        restored = max(0, min(int(indices.get(orientation, count // 2)), count - 1))
        indices[orientation] = restored
        context.update(orientation=orientation, slice=restored,
                       orientation_indices=indices, slice_count=count)
        self._core.update_cell_from_context(cell_id, context, reason=reason)
        self._core.locator_source_cell_id = int(cell_id)

    def crosshair(self) -> Optional[CrosshairSelection]:
        return self._core.crosshair

    def clear_crosshair(self) -> None:
        self._core.crosshair = None

    def locator_source_cell_id(self) -> Optional[int]:
        source = self._core.locator_source_cell_id
        return source if source is not None and self.is_cell_visible(source) else None

    def move_to_patient_point(
        self, selection: CrosshairSelection, targets: tuple[SliceTarget, ...],
        *, mapped_targets: tuple[DatasetSliceTarget, ...] = (),
    ) -> tuple[int, ...]:
        """Apply same-dataset and explicitly addressed spatial peers atomically.

        Imaging supplies mapped indices. No events are emitted until every target
        has been validated and committed, so listeners never see half a move.
        """
        point = tuple(float(v) for v in selection.patient_point)
        if len(point) != 3 or not all(math.isfinite(v) for v in point):
            raise ValueError("Crosshair needs three finite patient coordinates")
        if not selection.dataset_id or not targets:
            raise ValueError("Crosshair needs an assigned dataset and explicit targets")
        source = self._visible_cell(selection.source_cell_id)
        if not source.assigned or (self.context(selection.source_cell_id) or {}).get("dataset_id") != selection.dataset_id:
            raise ValueError("Crosshair source dataset changed before the point move")
        for target in mapped_targets:
            if (not isinstance(target, DatasetSliceTarget) or not target.dataset_id
                    or target.dataset_id == selection.dataset_id):
                raise ValueError("Mapped crosshair targets need an explicit different dataset identity")
        seen = set()
        for target in (*targets, *mapped_targets):
            if type(target.cell_id) is not int or target.cell_id in seen or not 0 <= target.cell_id < self.cell_count:
                raise ValueError("Crosshair targets must be unique existing cells")
            seen.add(target.cell_id)
            state = self._visible_cell(target.cell_id)
            context = self._core.context_copy(target.cell_id) or {}
            expected_id = target.dataset_id if target in mapped_targets else selection.dataset_id
            if (not state.assigned or context.get("dataset_id") != expected_id
                    or isinstance(target, DatasetSliceTarget) and target.dataset_id != expected_id):
                raise ValueError("Crosshair target dataset changed or lacks an explicit mapped identity")
            if target.orientation != state.orientation:
                raise ValueError("Crosshair must preserve each target's orientation")
            if (type(target.slice_count) is not int or type(target.slice_index) is not int
                    or target.slice_count < 1 or not 0 <= target.slice_index < target.slice_count):
                raise ValueError("Crosshair target slice is outside its plane bounds")
        if selection.source_cell_id not in seen:
            raise ValueError("Crosshair source must be one of the explicit targets")
        moved = []
        for target in (*targets, *mapped_targets):
            if self._core.cell(target.cell_id).slice_index != target.slice_index:
                self._core.set_slice(target.cell_id, target.slice_index, reason="crosshair patient point")
                moved.append(target.cell_id)
        self._core.crosshair = CrosshairSelection(selection.source_cell_id, selection.dataset_id, point)
        self._core.locator_source_cell_id = selection.source_cell_id
        return tuple(moved)

    def import_context(
        self,
        cell_id: int,
        context: Mapping[str, Any],
        reason: str = "context import",
    ) -> Nav2CellState:
        return self._core.update_cell_from_context(
            cell_id,
            dict(context),
            reason=reason,
        )

    def apply_contexts(self, contexts: Mapping[int, Mapping[str, Any]], *, reason="apply planes") -> None:
        """Validate every addressed cell before atomically publishing any change."""
        staged = deepcopy(self._core)
        for cell_id, context in contexts.items():
            self._visible_cell(cell_id)
            old = self.context(cell_id) or {}
            if old.get("dataset_id") != context.get("dataset_id"):
                staged.assign_series(cell_id, context["series_index"], dict(context), reason=reason)
            else:
                staged.update_cell_from_context(cell_id, dict(context), reason=reason)
        self._core = staged

    def snapshot(self) -> dict[str, Any]:
        return self._core.snapshot()

    def workspace_snapshot(self) -> dict:
        """Allowlisted restorable state, without duplicate context authorities."""
        keys = ("dataset_id", "modality", "series_index", "series_kind", "orientation", "slice",
                "orientation_indices", "slice_count", "window_center", "window_width", "pet_min",
                "pet_max", "pet_colormap", "slab_mode", "slab_thickness_mm", "fusion_display", "zoom", "pan", "oblique")
        return {"cells": [{"cell_id": i, "display_rotations": deepcopy(self._existing_cell(i).display_rotations), "context": None if self.context(i) is None else
                          {k: v for k, v in self.context(i).items() if k in keys}}
                         for i in range(self.cell_count)],
                "active": self.active_cell_id(), "visible": self.visible_cell_ids(),
                "crosshair": asdict(self.crosshair()) if self.crosshair() else None,
                "locator": self.locator_source_cell_id(), "sync": asdict(self.scroll_sync())}

    @classmethod
    def from_workspace(cls, payload: dict, cell_count: int = 4):
        """Validate completely on a separate core; never coerce invalid saved state."""
        if not isinstance(payload, dict) or set(payload) != {"cells", "active", "visible", "crosshair", "locator", "sync"}:
            raise ValueError("Invalid navigation snapshot")
        cells = payload["cells"]
        if not isinstance(cells, list) or len(cells) != cell_count:
            raise ValueError("Project needs one record for each stable cell")
        staged = cls(cell_count)
        orientations = {"axial", "coronal", "sagittal", "oblique"}
        for i, item in enumerate(cells):
            if not isinstance(item, dict) or item.get("cell_id") != i or type(item.get("cell_id")) is not int or not {"cell_id", "context"} <= set(item) <= {"cell_id", "context", "display_rotations"}:
                raise ValueError("Project cell identities are invalid")
            rotations=item.get("display_rotations",{})
            if (not isinstance(rotations,dict) or len(rotations)>2048 or
                    any(not isinstance(k,str) or not 1<=len(k)<=16384 for k in rotations)):
                raise ValueError("Invalid saved display rotations")
            rotations={k:ViewTransform(rotation_deg=v).rotation_deg for k,v in rotations.items()}
            context = item["context"]
            if context is None:
                staged._existing_cell(i).display_rotations=rotations
                continue
            if not isinstance(context, dict) or not isinstance(context.get("dataset_id"), str) or not context["dataset_id"]:
                raise ValueError("Assigned cell needs a dataset identity")
            allowed = {"dataset_id", "modality", "series_index", "series_kind", "orientation", "slice",
                       "orientation_indices", "slice_count", "window_center", "window_width", "pet_min",
                       "pet_max", "pet_colormap", "slab_mode", "slab_thickness_mm", "fusion_display", "zoom", "pan", "oblique"}
            if not set(context) <= allowed:
                raise ValueError("Unsupported cell context fields")
            for key in ("series_index", "slice", "slice_count"):
                if type(context.get(key)) is not int or context[key] < (1 if key == "slice_count" else 0):
                    raise ValueError(f"Invalid saved {key}")
            plane = context.get("orientation")
            indices = context.get("orientation_indices")
            if (plane not in orientations or not isinstance(indices, dict) or indices.get(plane) != context["slice"]
                    or any(k not in orientations or type(v) is not int or v < 0 for k, v in indices.items())
                    or context["slice"] >= context["slice_count"]):
                raise ValueError("Invalid saved orientation/slice memory")
            for key in ("window_center", "window_width"):
                value = context.get(key)
                if value is not None and (type(value) not in (int, float) or not math.isfinite(value)
                                          or key == "window_width" and value <= 0):
                    raise ValueError("Invalid saved window/level")
            low, high = context.get("pet_min"), context.get("pet_max")
            if low is not None or high is not None:
                PetDisplay(low, high, context.get("pet_colormap", "Hot"))
            elif context.get("pet_colormap", "Hot") not in ("Hot", "Grayscale", "Inverse Gray", "Rainbow"):
                raise ValueError("Invalid PET colormap")
            staged.assign_series(i, context["series_index"], context)
            staged._existing_cell(i).display_rotations=rotations
        visible = payload["visible"]
        if not isinstance(visible, (tuple, list)):
            raise ValueError("Invalid visible cells")
        staged.set_visible_cells(tuple(visible))
        active = payload["active"]
        if type(active) is not int or active not in visible:
            raise ValueError("Active cell must be visible")
        staged._core.nav2_active_cell_id = active
        sync = payload["sync"]
        if (not isinstance(sync, dict) or set(sync) != {"enabled", "cell_ids"}
                or type(sync["enabled"]) is not bool or not isinstance(sync["cell_ids"], (list, tuple))
                or len(set(sync["cell_ids"])) != len(sync["cell_ids"])):
            raise ValueError("Invalid Sync state")
        for member in sync["cell_ids"]:
            staged.set_scroll_sync_member(member, True)
        staged.set_scroll_sync_enabled(sync["enabled"])
        point = payload["crosshair"]
        if point is not None:
            if not isinstance(point, dict) or set(point) != {"source_cell_id", "dataset_id", "patient_point"}:
                raise ValueError("Invalid saved crosshair")
            cell = staged._existing_cell(point["source_cell_id"])
            coords = point["patient_point"]
            if (not isinstance(coords, (list, tuple)) or len(coords) != 3
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in coords)
                    or (cell.context_copy() or {}).get("dataset_id") != point["dataset_id"]):
                raise ValueError("Invalid saved crosshair source/point")
            staged._core.crosshair = CrosshairSelection(point["source_cell_id"], point["dataset_id"], tuple(coords))
        locator = payload["locator"]
        if locator is not None and (type(locator) is not int or locator not in visible or not staged.state(locator).assigned):
            raise ValueError("Invalid locator source")
        staged._core.locator_source_cell_id = locator
        return staged

    def adopt_workspace(self, staged, *, preserve_presentations=False) -> None:
        """Commit an already validated navigation core without replacing the service."""
        core = deepcopy(staged._core)
        if not preserve_presentations:
            self.discard_inactive_presentations()
            self._presentations = deepcopy(staged._presentations)
            self._presentation_id = staged._presentation_id
        self._core = core
