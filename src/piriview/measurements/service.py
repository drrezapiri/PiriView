"""Sole owner of annotations, current draft, selection and bounded edit history."""
from dataclasses import replace
from uuid import uuid4
from .models import DistanceAnnotation, RoiAnnotation, GraphicAnnotation, GRAPHIC_KINDS, RulerDraft, point3, ROI_KINDS, MAX_ROI_POINTS
from math import dist
from .assisted_drawing import AssistedDrawing
from .roi import control_points
from piriview.core.provenance import Attribution, UserIdentity

MAX_ANNOTATIONS = 10000
MAX_HISTORY = 100


class MeasurementService(AssistedDrawing):
    def __init__(self, user: UserIdentity | None = None):
        self._current_user = user
        self._records = ()
        self._selected = None
        self._draft = None
        self._undo = []
        self._redo = []
        self.revision = 0
        self.saved_records = ()
        self._history_peers = []
        self._history_before = None
        self._assisted_guide = None

    def set_current_user(self, user: UserIdentity | None) -> None:
        if user is not None and not isinstance(user, UserIdentity):
            raise TypeError("Measurement session requires a valid user")
        self._current_user = user

    def new_attribution(self):
        return Attribution.capture(self._current_user) if self._current_user is not None else None

    def records(self, source_id=None):
        return self._records if source_id is None else tuple(a for a in self._records if a.source_id == source_id)

    @property
    def selected_id(self):
        return self._selected

    @property
    def draft(self):
        return self._draft

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)

    def get(self, annotation_id):
        return next((a for a in self._records if a.annotation_id == annotation_id), None)

    def acquire_quantitative_snapshot(self, annotation_id, expected_revision):
        from .snapshots import MeasurementSnapshot
        if self.revision != expected_revision:
            raise ValueError("stale_measurement")
        if self.draft is not None:
            raise ValueError("Finish or cancel the measurement draft before calculating")
        item = self.get(annotation_id)
        if getattr(item,'surface',None) is not None:raise ValueError('CPR surface ROIs are not anatomical-plane extraction regions')
        if not isinstance(item, RoiAnnotation) or item.view is None or item.view.display is None:
            raise ValueError("ROI statistics require a saved region and sampling conditions")
        return MeasurementSnapshot(item, self.revision)

    def select(self, annotation_id):
        if annotation_id is not None and self.get(annotation_id) is None:
            raise ValueError("Measurement no longer exists")
        self._selected = annotation_id

    @staticmethod
    def validate_records(records):
        records = tuple(records)
        if (len(records) > MAX_ANNOTATIONS or any(not isinstance(a, (DistanceAnnotation, RoiAnnotation, GraphicAnnotation)) for a in records)
                or len({a.annotation_id for a in records}) != len(records)):
            raise ValueError("Invalid or duplicate measurement records")
        for item in records:
            if isinstance(item,RoiAnnotation) and item.surface is not None:item.surface.area(item.points)
        return records

    def restore(self, records):
        records = self.validate_records(records)
        self._records = records
        self.saved_records = records
        self._history_before = None
        self._selected = None
        self._draft = None
        self._assisted_guide = None
        self._undo.clear()
        self._redo.clear()
        self.revision += 1

    def adopt_workspace(self, staged):
        self.restore(staged.records())

    def register_history_peer(self, capture, restore, reconcile=None):
        """An annotation participant joins this existing Undo stack, not a new one."""
        self._history_peers.append((capture, restore, reconcile))

    @property
    def transaction_active(self):
        return self._history_before is not None

    @staticmethod
    def depends_on_series(item, removed):
        fusion = item.view.fusion if item.view else None
        return item.source_id in removed or bool(fusion and
            (fusion.dataset_id in removed or fusion.overlay_source_id in removed))

    def stage_series_removal(self, removed, vascular):
        from types import SimpleNamespace
        from piriview.vascular.models import VascularAnnotations

        def records(items):
            return tuple(replace(item, view=replace(item.view, fusion=None))
                         if self.depends_on_series(item, removed) else item
                         for item in items if item.source_id not in removed)

        def prune(state, items):
            if not isinstance(state, VascularAnnotations):
                raise ValueError('An annotation history participant cannot release this series.')
            ids = {item.annotation_id for item in items}
            views = tuple(replace(v, recalled_measurement_id=None)
                          if v.recalled_measurement_id and v.recalled_measurement_id not in ids else v
                          for v in state.views if v.source_id not in removed)
            return replace(state, paths=tuple(p for p in state.paths if p.source.image_id not in removed),
                           views=views, orthogonals=tuple(o for o in state.orthogonals if o.source_id not in removed))

        def snapshot(value):
            original, selected, peers = value
            items = records(original)
            return (items, selected if any(i.annotation_id == selected for i in items) else None,
                    tuple(prune(peer, items) for peer in peers))

        def history(stack):
            pairs = ((snapshot(before), snapshot(after)) for before, after in stack)
            return [(before, after) for before, after in pairs if before != after]

        saved = records(self.saved_records)
        return SimpleNamespace(current=snapshot(self._snapshot()), saved=saved,
            saved_vascular=prune(vascular.saved, saved), undo=history(self._undo), redo=history(self._redo),
            removed_views=tuple(v for v in vascular.annotations.views if v.source_id in removed))

    def publish_series_removal(self, staged, vascular):
        self._records, self._selected, peers = staged.current
        for (_, restore, _), peer in zip(self._history_peers, peers):
            if peer != vascular.annotations:
                restore(peer)
        self._undo[:], self._redo[:] = staged.undo, staged.redo
        self.saved_records, vascular.saved = staged.saved, staged.saved_vascular
        self._assisted_guide = None
        self.revision += 1

    def _snapshot(self):
        return self._records, self._selected, tuple(capture() for capture, _, _ in self._history_peers)

    def _apply_snapshot(self, snapshot):
        self._records, self._selected = snapshot[:2]
        self.cancel()
        for (_, restore, _), value in zip(self._history_peers, snapshot[2]):restore(value)
        self.revision += 1

    def begin_transaction(self):
        if self._history_before is not None:raise ValueError('Finish the current annotation gesture first')
        self._history_before = self._snapshot()

    def end_transaction(self, cancel=False):
        if not cancel and self._history_before is not None:
            for _, _, reconcile in self._history_peers:
                if reconcile:reconcile()
        before, self._history_before = self._history_before, None
        if before is None:return
        after = self._snapshot()
        if cancel:
            if before != after:self._apply_snapshot(before)
        elif before[0] != after[0] or before[2] != after[2]:
            self._undo.append((before, after));del self._undo[:-MAX_HISTORY]
            self._redo.clear()

    def transaction(self, action):
        if self._history_before is not None:return action()
        self.begin_transaction()
        try:
            result = action()
            self.end_transaction()
        except Exception:
            self.end_transaction(True);raise
        return result

    def mark_saved(self, records=None):
        self.saved_records = self._records if records is None else tuple(records)

    def _commit(self, records, selected):
        records = self.validate_records(records)
        self._draft = None
        self._assisted_guide = None
        if records == self._records:return
        def apply():
            self._records, self._selected = records, selected
            self.revision += 1
        self.transaction(apply)

    def put(self, annotation):
        if not isinstance(annotation, (DistanceAnnotation, RoiAnnotation, GraphicAnnotation)):
            raise ValueError("Unsupported measurement kind")
        found = self.get(annotation.annotation_id)
        records = tuple(annotation if a.annotation_id == annotation.annotation_id else a for a in self._records)
        self._commit(records if found else (*records, annotation), annotation.annotation_id)

    def delete(self, annotation_id):
        if self.get(annotation_id) is not None:
            self._commit(tuple(a for a in self._records if a.annotation_id != annotation_id), None)

    def reorder(self, annotation_id, direction):
        if direction not in (-1, 1):
            raise ValueError("Measurement order requires one step up or down")
        item = self.get(annotation_id)
        if item is None:
            return
        index = next(i for i, a in enumerate(self._records) if a.annotation_id == annotation_id)
        position = index + direction
        if 0 <= position < len(self._records):
            records = list(self._records)
            records[index], records[position] = records[position], records[index]
            self._commit(records, annotation_id)

    def undo(self):
        if self._history_before is not None:
            self.end_transaction(True);return
        if self._draft is not None:
            self.cancel()
            return
        self.cancel()
        if self._undo:
            command = self._undo.pop()
            self._redo.append(command)
            self._apply_snapshot(command[0])

    def redo(self):
        if self._history_before is not None:
            self.end_transaction(True);return
        if self._draft is not None:
            self.cancel()
            return
        self.cancel()
        if self._redo:
            command = self._redo.pop()
            self._undo.append(command)
            self._apply_snapshot(command[1])

    def begin(self, target, point, annotation_id=None, endpoint=None, label_anchor=None, kind="distance"):
        self.cancel()
        original = self.get(annotation_id)
        if annotation_id is not None and (original is None or original.source_id != target.source_id
                                         or not original.plane.coplanar(target.plane)
                                         or not _compatible_surface(original,target)):
            raise ValueError("Measurement does not belong to this source plane")
        self.select(annotation_id)
        if (not target.editable and endpoint != "label") or original is not None and endpoint not in (*range(len(control_points(original))), "body", "label"):
            return
        if original is None:
            if kind not in ("distance", *ROI_KINDS, *GRAPHIC_KINDS):
                raise ValueError("Unsupported measurement tool")
            # Identities remain stable through deletion/undo; names are readable labels.
            prefix = kind.title() + " "
            numbers = [int(a.name[len(prefix):]) for a in self._records if a.name.startswith(prefix) and a.name[len(prefix):].isdigit()]
            name = f"{prefix}{max(numbers, default=0) + 1}"
            path = kind in ("polygon", "freehand")
            self._draft = RulerDraft(target, str(uuid4()), name, (point3(point),) if path or kind == "text" else (point3(point), point3(point)),
                                    "path" if path else 0 if kind == "text" else 1, start_point=point3(point), kind=kind)
        else:
            self._draft = RulerDraft(target, original.annotation_id, original.name, original.points, endpoint, original,
                                    point3(point), original.label_position,
                                    point3(label_anchor) if label_anchor is not None else original.label_position, original.kind,
                                    extra_contours=getattr(original, "extra_contours", ()))

    def add_vertex(self, point):
        draft = self._draft
        if draft and draft.endpoint == "path":
            point = point3(point)
            spacing = min(dist((0, 0, 0), draft.target.plane.row_step), dist((0, 0, 0), draft.target.plane.column_step))
            minimum = max(1e-6, spacing * .5) if draft.kind == "freehand" else 1e-6
            if dist(point, draft.points[-1]) >= minimum:
                if len(draft.points) >= MAX_ROI_POINTS:
                    self._draft = replace(draft, invalid_reason="Contour exceeded 4096 points; draw a shorter contour")
                else:
                    self._draft = replace(draft, points=(*draft.points, point), preview_point=None)

    def remove_vertex(self):
        if self.remove_magnetic_anchor():
            return
        if self._draft and self._draft.kind == "polygon" and self._draft.endpoint == "path":
            if len(self._draft.points) > 1:
                self._draft = replace(self._draft, points=self._draft.points[:-1], invalid_reason="")
            else:
                self.cancel()

    def move(self, point):
        if self._draft is not None:
            draft = self._draft
            delta = tuple(a-b for a, b in zip(point3(point), draft.start_point))
            shifted = lambda p: tuple(a+b for a, b in zip(p, delta))
            if draft.endpoint == "path":
                if draft.kind == "freehand":
                    self.add_vertex(point)
                else:
                    self._draft = replace(draft, preview_point=point3(point))
            elif draft.endpoint == "body":
                self._draft = replace(draft, points=tuple(shifted(p) for p in draft.original.points),
                                      extra_contours=tuple(tuple(shifted(p) for p in c) for c in getattr(draft.original, "extra_contours", ())),
                                      label_position=shifted(draft.original.label_position) if draft.original.label_position else None)
            elif draft.endpoint == "label":
                label = shifted(draft.label_start) if draft.label_start else None
                if max(abs(v) for v in delta) < 1e-9:
                    label = draft.original.label_position
                self._draft = replace(draft, label_position=label)
            else:
                if type(draft.endpoint) is not int:
                    return
                points = list(draft.points)
                extra = [list(c) for c in draft.extra_contours]
                index = draft.endpoint
                for contour in (points, *extra):
                    if index < len(contour):
                        closed=len(contour)>2 and contour[0]==contour[-1]
                        contour[index] = point3(point)
                        if closed and index in (0,len(contour)-1):contour[0]=contour[-1]=point3(point)
                        break
                    index -= len(contour)
                self._draft = replace(draft, points=tuple(points), extra_contours=tuple(tuple(c) for c in extra))

    def candidate(self):
        draft = self._draft
        if draft is None or draft.invalid_reason:
            return None
        try:
            if draft.original:
                # The shape's basis stays physical (especially ellipse axes).
                # A different coplanar view only changes the sampling snapshot.
                changed = draft.points != draft.original.points or draft.extra_contours != getattr(draft.original, "extra_contours", ())
                view = draft.target.view
                if view and draft.original.view and draft.original.view.fusion:
                    old = draft.original.view
                    display = view.display
                    same_fusion = view.fusion is not None and view.fusion.dataset_id == old.fusion.dataset_id
                    if display and not same_fusion and old.display:
                        display = replace(display, pet_min=old.display.pet_min, pet_max=old.display.pet_max, pet_colormap=old.display.pet_colormap)
                    view = replace(view, fusion=view.fusion if same_fusion else old.fusion, display=display)
                extra = {"view": view} if changed else {}
                if isinstance(draft.original, RoiAnnotation):
                    extra["extra_contours"] = draft.extra_contours
                if changed and getattr(draft.original, "analysis", None) is not None:
                    extra["analysis"] = replace(draft.original.analysis, manually_edited=True)
                if draft.endpoint == "addition":
                    extra.update(analysis=draft.analysis, view=draft.original.view)
                return replace(draft.original, points=draft.points, label_position=draft.label_position, **extra)
            cls = DistanceAnnotation if draft.kind == "distance" else GraphicAnnotation if draft.kind in GRAPHIC_KINDS else RoiAnnotation
            extra = ({"kind": draft.kind, "analysis": draft.analysis, "extra_contours": draft.extra_contours} if cls is RoiAnnotation else
                     {"kind": draft.kind} if cls is GraphicAnnotation else {})
            extra["association"] = draft.target.association
            if draft.target.surface is not None and extra['association'] is not None:
                surface=draft.target.surface
                import numpy as np
                extra['association']=replace(extra['association'],position_mm=float(np.interp(draft.points[0][0],surface.stations,surface.path_positions)))
            if cls is not GraphicAnnotation:extra['surface']=draft.target.surface
            creator = self.new_attribution()
            if creator is not None:
                extra["created_by"] = creator
            return cls(draft.annotation_id, draft.target.source_id, draft.name, draft.target.plane, draft.points,
                       note=draft.note, view=draft.target.view, **extra)
        except ValueError:
            return None

    def finish(self):
        item = self.candidate()
        self._draft = None
        if item is not None:
            self.put(item)

    def cancel(self):
        self._draft = None
        self._assisted_guide = None

    def edit_text(self, annotation_id, name, note):
        original = self.get(annotation_id)
        if original is None:
            raise ValueError("Measurement no longer exists")
        self.put(replace(original, name=name.strip(), note=note.strip()))

    def set_draft_text(self, name, note):
        if self.draft is None or self.draft.original is not None or self.draft.kind != "text":
            raise ValueError("No new text annotation to edit")
        self._draft = replace(self.draft, name=name.strip(), note=note.strip())


def _compatible_surface(item,target):
    surface=getattr(item,'surface',None)
    return surface.compatible(target.surface) if surface is not None else target.surface is None

