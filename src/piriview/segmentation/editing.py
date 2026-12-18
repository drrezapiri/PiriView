"""Transactional label editing and bounded sparse history; no navigation or Qt."""
from dataclasses import dataclass, replace
import colorsys
from uuid import uuid4
import numpy as np
from piriview.segmentation.models import LabelMap, LabelMapPreview, SegmentLabel, SegmentAssociation


def readonly(array):
    array.flags.writeable = False
    return array


def label_storage(values, value):
    if values.dtype.kind == 'b' or value > np.iinfo(values.dtype).max:
        return readonly(values.astype(np.int64))
    return values


def label_color(value):
    return tuple(round(channel * 255) for channel in
                 colorsys.hsv_to_rgb((value * .61803398875) % 1, .7, 1))


def imported_label_name(item, label):
    """Use a binary mask's filename when it has no meaningful label metadata."""
    if len(item.labels) != 1 or label.name.strip().casefold() != f"label {label.value}".casefold():
        return label.name
    name = item.name.strip()
    lower = name.casefold()
    if lower.endswith(".nii.gz"):
        name = name[:-7]
    else:
        for suffix in (".nii", ".nrrd", ".mha", ".mhd"):
            if lower.endswith(suffix):
                name = name[:-len(suffix)]
                break
    name = name.replace("_", " ").strip()
    for suffix in (" mask", "-mask"):
        if name.casefold().endswith(suffix):
            name = name[:-len(suffix)].rstrip(" _-")
            break
    return name or label.name


def native_slice(mask, plane):
    """Resolve a displayed plane to an exact original-mask slice (any native axis)."""
    inverse = np.linalg.inv(mask.affine)
    origin = inverse[:3, :3] @ plane.origin + inverse[:3, 3]
    steps = inverse[:3, :3] @ np.column_stack((plane.row_step, plane.column_step))
    axes = np.flatnonzero(np.all(np.abs(steps) < 1e-6, axis=1))
    if len(axes) != 1:
        raise ValueError("Brush editing needs a plane aligned with the original mask grid")
    axis = int(axes[0])
    index = int(round(origin[axis]))
    if abs(origin[axis]-index) > 1e-4 or not 0 <= index < mask.values.shape[::-1][axis]:
        raise ValueError("This plane is between original mask slices; use a matching reference or native mask view")
    return axis, index


def capsule_indices(mask, axis, index, start, end, radius):
    """Voxel centres within a physical capsule, bounded to one original slice."""
    start, end = np.asarray(start, float), np.asarray(end, float)
    if start.shape != (3,) or end.shape != (3,) or not np.isfinite([*start, *end, radius]).all() or radius <= 0:
        raise ValueError("Brush coordinates and radius must be finite and positive")
    inverse = np.linalg.inv(mask.affine)
    a, b = (inverse[:3, :3] @ p + inverse[:3, 3] for p in (start, end))
    reach = np.linalg.norm(inverse[:3, :3], axis=1) * radius
    sizes = np.array(mask.values.shape[::-1])
    lo = np.maximum(0, np.ceil(np.minimum(a, b)-reach-1e-8).astype(int))
    hi = np.minimum(sizes-1, np.floor(np.maximum(a, b)+reach+1e-8).astype(int))
    lo[axis] = hi[axis] = index
    if np.any(lo > hi):
        return np.empty(0, np.int64)
    xyz = np.stack(np.meshgrid(*(np.arange(l, h+1) for l, h in zip(lo, hi)), indexing="ij"), axis=-1).reshape(-1, 3)
    points = xyz @ mask.affine[:3, :3].T + mask.affine[:3, 3]
    delta = end-start
    length2 = float(delta @ delta)
    t = np.clip((points-start) @ delta / length2, 0, 1) if length2 else np.zeros(len(points))
    inside = np.sum((points-start-t[:, None]*delta)**2, axis=1) <= radius**2 + 1e-8
    xyz = xyz[inside]
    return np.ravel_multi_index(tuple(xyz[:, ::-1].T), mask.values.shape)


@dataclass
class Stroke:
    identity: tuple[str, int]
    target: object
    original: LabelMap
    values: np.ndarray
    axis: int
    index: int
    radius: float
    erase: bool
    qualifier: object | None = None
    description: str = ""
    last: tuple | None = None
    touched: set | None = None
    effect: bool = False  # reviewed bulk edit; shares the single pending-edit owner
    computing: bool = False
    cancel_event: object | None = None
    selected_count: int = 0
    capped: bool = False
    plane_selection: object | None = None
    starting_revision: int | None = None
    prepared_changes: object | None = None
    volume_context: tuple | None = None


@dataclass(frozen=True)
class EditAction:
    identity: str
    before_labels: tuple
    after_labels: tuple
    indices: np.ndarray
    before_values: np.ndarray
    after_values: np.ndarray
    before_selection: tuple | None
    after_selection: tuple | None
    description: str
    created: LabelMap | None = None  # metadata only; an empty array, not a volume copy
    shape: tuple = ()
    before_prediction_provenance: object = None
    after_prediction_provenance: object = None

    @property
    def bytes(self):
        return (self.indices.nbytes + self.before_values.nbytes + self.after_values.nbytes
                + sum((len(k.points)+len(k.anchors))*80 for label in (*self.before_labels, *self.after_labels)
                      for k in label.key_contours))


@dataclass(frozen=True)
class Element:
    value: int
    voxels: int
    volume_ml: float
    centre: tuple


@dataclass(frozen=True)
class ElementSnapshot:
    identity: tuple
    revision: int
    labels: np.ndarray
    elements: tuple[Element, ...]


def _patch_elements(snapshot, values, source, source_value, new_value, history_bytes):
    from piriview.core.snapshots import immutable_patch, immutable_patch_bytes
    from .effects import BATCH_SIZE
    from .processing_memory import require_memory
    from .result_preparation import check_history, undo_bytes

    # Component IDs are dense and positive. Gather only the reviewed indices
    # in bounded chunks, without allocating another volume-sized selection.
    chosen = set(values)
    count = sum(e.voxels for e in snapshot.elements if e.value in chosen)
    dtype = source.dtype
    low, high = (0, 1) if dtype.kind == "b" else (np.iinfo(dtype).min, np.iinfo(dtype).max)
    if not low <= new_value <= high:
        dtype = np.promote_types(dtype, np.min_scalar_type(new_value))
        if dtype.kind not in "iu":
            raise ValueError("Destination cannot be represented by this integer labelmap")
    check_history(count, dtype, history_bytes)
    lookup_size = len(snapshot.elements) + 1
    storage_bytes = (immutable_patch_bytes(source) if dtype == source.dtype
                     else source.size * dtype.itemsize * 3)
    require_memory(storage_bytes + undo_bytes(count, dtype) + count * dtype.itemsize
                   + lookup_size + min(BATCH_SIZE, source.size) * 32, "Moving selected elements")
    lookup = np.zeros(lookup_size, bool)
    lookup[list(chosen)] = True
    indices = np.empty(count, np.int64)
    components = snapshot.labels.reshape(-1)
    offset = 0
    for start in range(0, components.size, BATCH_SIZE):
        local = np.flatnonzero(lookup[components[start:start + BATCH_SIZE]]) + start
        if not np.all(source.flat[local] == source_value):
            raise ValueError("Source voxels changed; refresh Elements before continuing")
        indices[offset:offset + len(local)] = local
        offset += len(local)
    if offset != count:
        raise ValueError("Selected components changed; refresh Elements before continuing")
    pixels = immutable_patch(source.astype(dtype, copy=False), indices,
                             np.broadcast_to(np.array(new_value, dtype), (count,)))
    return pixels, indices


@dataclass(frozen=True)
class PreparedCombination:
    revision: int
    item: LabelMap
    changed_indices: np.ndarray
    overlap_voxels: int


@dataclass(frozen=True)
class AcceptedPredictionAction:
    maps: tuple[LabelMap, ...]
    before_selection: tuple | None
    after_selection: tuple | None
    description: str = 'Accept AI predictions'

    @property
    def bytes(self):
        return sum(m.values.nbytes for m in self.maps)


class EditingMixin:
    HISTORY_BYTES = 256 * 1024 * 1024
    HISTORY_STEPS = 64

    def initialize_editing(self):
        pending = getattr(self, "_stroke", None)
        if pending is not None and pending.cancel_event is not None:
            pending.cancel_event.set()
        self._selected = None
        self._stroke = None
        self._contour_draft = None
        self._undo, self._redo = [], []
        self._highlight = None

    @property
    def selected(self):
        return self._selected

    @property
    def stroke(self):
        return self._stroke

    @property
    def can_undo(self):
        return bool(self._undo) and self._stroke is None and self._contour_draft is None

    @property
    def can_redo(self):
        return bool(self._redo) and self._stroke is None and self._contour_draft is None

    def edited(self):
        self._revision += 1
        self._cache.clear()
        self._highlight = None

    def select(self, identity):
        if identity is not None:
            identity = tuple(identity)
            self.label(identity)
        if identity != self._selected:
            self.cancel_stroke()
            self._selected = identity
            self.edited()

    def label(self, identity=None):
        identity = identity or self._selected
        if identity is None:
            raise ValueError("Create or select a segment first")
        item = self.get(identity[0])
        label = next((label for label in item.labels if label.value == identity[1]), None)
        if label is None:
            raise ValueError("The selected segment no longer exists")
        return item, label

    def _record(self, before, after, indices, description, selected, *, created=False, prepared=None):
        if before.segmentation_id in self._read_only_mask_ids:
            raise ValueError('Reference-only segmentation cannot be edited')
        if after.prediction_provenance is not None:
            after = replace(after, prediction_provenance=replace(after.prediction_provenance,
                                                                 last_edited_by=self.new_attribution()))
        indices = np.asarray(indices, dtype=np.int64)
        if prepared is not None:
            if created or prepared.source is not before.values or prepared.indices is not indices:
                raise ValueError("Prepared Undo does not match the original segmentation")
            old, new = prepared.before, prepared.after
            touched = prepared.touched_values
        else:
            old = (np.empty(0, dtype=after.values.dtype) if created
                   else before.values.reshape(-1)[indices])
            new = after.values.reshape(-1)[indices]
            touched = set(np.unique(old)) | set(np.unique(new))
        previous = {label.value: label for label in before.labels} if not created else {}
        editor = self.new_attribution()
        after = replace(after, labels=tuple(
            replace(label, last_edited_by=editor) if label.value in previous and
            (label.value in touched or label != previous[label.value]) else label
            for label in after.labels))
        action = EditAction(after.segmentation_id, () if created else before.labels, after.labels,
            readonly(indices), readonly(old), readonly(new), self._selected, selected, description,
            replace(after, values=np.empty(0, dtype=after.values.dtype)) if created else None,
            after.values.shape if created else (), before.prediction_provenance, after.prediction_provenance)
        if action.bytes > self.HISTORY_BYTES:
            raise ValueError("This edit exceeds the 256 MiB undo budget; use a smaller region")
        self._maps[after.segmentation_id] = after
        self._selected = selected
        self._undo.append(action)
        self._redo.clear()
        while len(self._undo) > self.HISTORY_STEPS or sum(a.bytes for a in self._undo) > self.HISTORY_BYTES:
            self._undo.pop(0)
        self.edited()

    def create_segment(self, target_id, shape, affine, name, *, map_id=None):
        self.cancel_stroke()
        name = name.strip()
        if not name:
            raise ValueError("Enter a segment name")
        created = map_id is None
        if created:
            affine = np.array(affine, dtype=float, copy=True)
            if len(shape) != 3 or any(int(n) != n or n <= 0 for n in shape) or affine.shape != (4, 4) or not np.isfinite(affine).all() or abs(np.linalg.det(affine[:3, :3])) < 1e-12:
                raise ValueError("New segments need valid physical volume geometry")
            item = LabelMap("seg:manual:"+uuid4().hex, "", "Manual segments", readonly(np.zeros(shape, np.int64)),
                readonly(affine), target_id, (), "Created on original image grid", associations=(SegmentAssociation(target_id),),
                created_by=self.new_attribution())
        else:
            item = self.get(map_id)
        if len(item.labels) >= 4096:
            raise ValueError("A labelmap can contain at most 4096 segments")
        used = {label.value for label in item.labels}
        value = next(v for v in range(1, len(used)+2) if v not in used)
        color = label_color(value)
        after = replace(item, values=label_storage(item.values, value),
                        labels=item.labels+(SegmentLabel(value, name, color, created_by=self.new_attribution(), origin='manual'),))
        self._record(item, after, [], "Create segment", (item.segmentation_id, value), created=created)
        return self._selected

    def create_segmentation(self, target_id, shape, affine, name):
        """Create an independent empty labelmap on the active image grid."""
        self.cancel_stroke()
        name = name.strip()
        affine = np.array(affine, dtype=float, copy=True)
        if not name:
            raise ValueError('Enter a segmentation name')
        if (len(shape) != 3 or any(int(n) != n or n <= 0 for n in shape)
                or affine.shape != (4, 4) or not np.isfinite(affine).all()
                or abs(np.linalg.det(affine[:3, :3])) < 1e-12):
            raise ValueError('New segmentation needs valid physical volume geometry')
        item = LabelMap('seg:manual:' + uuid4().hex, '', name,
            readonly(np.zeros(shape, np.int64)), readonly(affine), target_id, (),
            'Created on original image grid', associations=(SegmentAssociation(target_id),),
            created_by=self.new_attribution())
        self._record(item, item, [], 'Create segmentation', None, created=True)
        return item.segmentation_id

    def prepare_combination(self, segmentation_ids, name, overlap_policy="error"):
        """Build a new exact-grid multiclass owner without mutating live state."""
        identities = tuple(segmentation_ids)
        if len(identities) < 2 or len(set(identities)) != len(identities):
            raise ValueError("Select at least two different segmentations")
        name = str(name).strip()
        if not name:
            raise ValueError("Enter a name for the combined segmentation")
        if overlap_policy not in ("error", "first", "last"):
            raise ValueError("Choose how overlapping voxels should be handled")
        try:
            items = tuple(self.get(identity) for identity in identities)
        except KeyError as error:
            raise ValueError("A selected segmentation is no longer available") from error
        reference = items[0]
        if any(item.values.shape != reference.values.shape or
               not np.allclose(item.affine, reference.affine, rtol=0, atol=1e-4)
               for item in items[1:]):
            raise ValueError("Selected segmentations need the same native voxel grid; no resampling was performed")
        if any(item.target_dataset_id != reference.target_dataset_id for item in items[1:]):
            raise ValueError("Selected segmentations need the same reviewed coordinate anchor")
        if any(not item.labels for item in items):
            raise ValueError("Every selected segmentation needs at least one segment")
        if sum(len(item.labels) for item in items) > 4096:
            raise ValueError("A combined labelmap can contain at most 4096 segments")

        used, mappings, labels = set(), {}, []
        for item in items:
            mapping = {}
            for label in item.labels:
                value = label.value
                if value in used:
                    value = 1
                    while value in used:
                        value += 1
                used.add(value)
                generic = len(item.labels) == 1 and label.name.strip().casefold() == f"label {label.value}".casefold()
                labels.append(SegmentLabel(value, imported_label_name(item, label),
                                           label_color(value) if generic else label.color,
                                           label.visible, label.locked, label.key_contours, label.created_by, origin='derived'))
                mapping[label.value] = value
            mappings[item.segmentation_id] = mapping

        values = np.zeros(reference.values.shape, dtype=np.int64)
        flat = values.reshape(-1)
        conflicts = np.zeros(flat.shape, dtype=bool)
        association_values = {}
        all_values = {label.value for label in labels}
        for item in items:
            mapping = mappings[item.segmentation_id]
            source = item.values.reshape(-1)
            indices = np.flatnonzero(source)
            if len(indices):
                old = np.asarray(sorted(mapping), dtype=np.int64)
                new = np.asarray([mapping[value] for value in old], dtype=np.int64)
                positions = np.searchsorted(old, source[indices])
                if np.any(positions >= len(old)) or np.any(old[np.minimum(positions, len(old)-1)] != source[indices]):
                    raise ValueError("Segmentation voxels do not match their declared labels")
                incoming = new[positions]
                overlap = flat[indices] != 0
                conflicts[indices[overlap]] = True
                if overlap_policy == "first":
                    indices, incoming = indices[~overlap], incoming[~overlap]
                flat[indices] = incoming
            for association in item.image_associations:
                selected = mapping.values() if association.label_values is None else (
                    mapping[value] for value in association.label_values)
                association_values.setdefault(association.target_dataset_id, set()).update(selected)
        overlap_voxels = int(np.count_nonzero(conflicts))
        if overlap_voxels and overlap_policy == "error":
            unit = "voxel" if overlap_voxels == 1 else "voxels"
            raise ValueError(f"Selected segmentations overlap in {overlap_voxels:,} {unit}; choose which source should win")

        associations = tuple(SegmentAssociation(target, None if selected == all_values else tuple(sorted(selected)))
                             for target, selected in association_values.items() if selected)
        policy = {"error": "no overlaps", "first": "earlier source wins",
                  "last": "later source wins"}[overlap_policy]
        description = f"Combined from {len(items)} exact-grid segmentations · {policy}"
        values = readonly(np.ascontiguousarray(values))
        affine = readonly(np.array(reference.affine, dtype=float, copy=True))
        combined = LabelMap("seg:combined:" + uuid4().hex, "", name, values, affine,
                            reference.target_dataset_id, tuple(labels), description,
                            reference.opacity, associations, self.new_attribution())
        return PreparedCombination(self.revision, combined,
                                   readonly(np.flatnonzero(values.reshape(-1))), overlap_voxels)

    def commit_combination(self, prepared):
        if not isinstance(prepared, PreparedCombination):
            raise TypeError("Expected a prepared segmentation combination")
        if self._stroke is not None or prepared.revision != self.revision:
            raise ValueError("Segments changed while combining; review the selection again")
        item = prepared.item
        before = replace(item, values=np.empty(0, dtype=item.values.dtype), labels=())
        selected = (item.segmentation_id, item.labels[0].value)
        self._record(before, item, prepared.changed_indices, "Combine segmentations", selected, created=True)
        return selected

    @property
    def contour_draft(self):
        return self._contour_draft

    def set_contour_draft(self, draft):
        """The single segmentation owner holds unfinished vector edits too."""
        self.cancel_stroke()
        self._contour_draft = draft

    def set_key_contour(self, key, *, axis=None, index=None):
        from .contours import validate_keys
        item, label = self.label()
        if label.locked or not label.visible:
            raise ValueError("Show and unlock the selected segment before editing keys")
        axis, index = (key.axis, key.index) if key is not None else (axis, index)
        keys = tuple(k for k in label.key_contours if (k.axis, k.index) != (axis, index))
        keys = tuple(sorted((*keys, key) if key is not None else keys, key=lambda k: (k.axis, k.index)))
        validate_keys(keys, item.values.shape)
        self.cancel_stroke()
        if keys == label.key_contours:
            return
        updated = replace(label, key_contours=keys)
        after = replace(item, labels=tuple(updated if x.value == label.value else x for x in item.labels))
        self._record(item, after, [], "Magnetic key contour", self.selected)

    def update_label(self, identity, **changes):
        self.cancel_stroke()
        item, label = self.label(identity)
        if not set(changes) <= {"name", "color", "visible", "locked"}:
            raise ValueError("Unsupported segment property")
        if "name" in changes:
            changes["name"] = changes["name"].strip()
            if not changes["name"]:
                raise ValueError("Enter a segment name")
        if "color" in changes:
            color = tuple(changes["color"])
            if len(color) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in color):
                raise ValueError("Color must be three integers from 0 to 255")
            changes["color"] = color
        if any(type(changes[k]) is not bool for k in ("visible", "locked") if k in changes):
            raise ValueError("Visibility and lock must be boolean")
        updated = replace(label, **changes)
        if updated == label:
            return
        after = replace(item, labels=tuple(updated if x.value == label.value else x for x in item.labels))
        self._record(item, after, [], "Segment properties", self._selected)

    def delete_segment(self, identity):
        self.cancel_stroke()
        item, label = self.label(identity)
        if label.locked:
            raise ValueError("Unlock this segment before deleting it")
        # Removing metadata is safe only after removing explicit subset references.
        if any(a.label_values is not None and label.value in a.label_values for a in item.image_associations):
            raise ValueError("Remove this label from Associated series subsets before deleting it")
        indices = np.flatnonzero(item.values.reshape(-1) == label.value)
        values = item.values.copy(); values.reshape(-1)[indices] = 0
        after = replace(item, values=readonly(values), labels=tuple(x for x in item.labels if x.value != label.value))
        self._record(item, after, indices, "Delete segment", None)

    def begin_stroke(self, target, plane, radius, erase=False, qualifier=None, description="", *, plane_selection=None):
        self.cancel_stroke()
        item, label = self.label()
        if self.is_read_only_mask(item.segmentation_id):
            raise ValueError('Reference-only segmentation cannot be edited')
        if label.locked or not label.visible:
            raise ValueError("Show and unlock the selected segment before editing")
        if not np.isfinite(radius) or not .05 <= radius <= 250:
            raise ValueError("Brush radius must be between 0.05 and 250 mm")
        if qualifier is not None and not callable(qualifier):
            raise ValueError("Stroke qualifier must be callable")
        axis, index = (-1,-1) if getattr(target,'footprint',None) is not None else native_slice(item, plane)
        self._stroke = Stroke(self._selected, target, item, item.values.copy(), axis, index, radius,
                              bool(erase), qualifier, str(description), touched=set(),plane_selection=plane_selection,
                              starting_revision=self.revision)
        self.edited()

    def extend_stroke(self, point, resolver=None):
        draft = self._stroke
        if draft is None or draft.effect:
            return
        if point is None:
            draft.last = None
            return
        footprint=getattr(draft.target,'footprint',None)
        if footprint is not None:
            ids=footprint.indices(draft.original,draft.plane_selection,
                capsule=(draft.last or point,point,draft.radius))
        else:ids = capsule_indices(draft.original, draft.axis, draft.index, draft.last or point, point, draft.radius)
        self._apply_edit_indices(ids, resolver)
        draft.last = tuple(point)

    def _apply_edit_indices(self, ids, resolver=None):
        """Shared value gating and lock protection for strokes and bulk effects."""
        draft = self._stroke
        if len(ids) and draft.qualifier is not None:
            xyz = np.stack(np.unravel_index(ids, draft.values.shape), axis=1)[:, ::-1]
            points = xyz @ draft.original.affine[:3, :3].T + draft.original.affine[:3, 3]
            allowed = np.asarray(draft.qualifier(points), dtype=bool)
            if allowed.shape != (len(ids),):
                raise ValueError("Stroke qualifier returned an invalid selection")
            ids = ids[allowed]
        flat = draft.values.reshape(-1)
        label_value = draft.identity[1]
        if draft.erase:
            ids = ids[flat[ids] == label_value]
        else:
            locked = [x.value for x in draft.original.labels if x.locked]
            ids = ids[~np.isin(flat[ids], locked)]
            # Other shared labelmaps can have different native grids. Protect
            # their locked regions through existing approved coordinate mappings.
            if len(ids):
                xyz = np.stack(np.unravel_index(ids, draft.values.shape), axis=1)[:, ::-1]
                points = xyz @ draft.original.affine[:3, :3].T + draft.original.affine[:3, 3]
                protected = np.zeros(len(ids), bool)
                for other in self.maps():
                    locks = [x.value for x in other.labels if x.locked]
                    if other.segmentation_id == draft.identity[0] or not locks:
                        continue
                    mapping = self.mapping(other, draft.original.target_dataset_id, resolver)
                    if mapping.transform is None:
                        continue
                    # Transform maps other anchor -> active anchor.
                    transform = mapping.transform.inverse()
                    mapped = transform.points(points)
                    inv = np.linalg.inv(other.affine)
                    voxels = mapped @ inv[:3, :3].T + inv[:3, 3]
                    inside = np.all((voxels >= -.5) & (voxels < np.array(other.values.shape[::-1])-.5), axis=1)
                    nearest = np.floor(voxels[inside]+.5).astype(int)
                    protected[inside] |= np.isin(other.values[tuple(nearest[:, ::-1].T)], locks)
                ids = ids[~protected]
            ids = ids[flat[ids] != label_value]
        if len(ids):
            flat[ids] = 0 if draft.erase else label_value
            draft.touched.update(ids.tolist())
            self.edited()

    def preview_effect(self, target, plane, index_batches, *, erase=False,
                       qualifier=None, resolver=None, description="Segment effect"):
        """Review a bounded candidate through the same owner/history as painting.

        Callers supply original-grid indices, never a displayed/resampled mask.
        Nothing is committed until finish_stroke; cancellation discards the candidate.
        """
        self.begin_stroke(target, plane, .05, erase, qualifier, description)
        self._stroke.effect = True
        try:
            for indices in index_batches:
                indices = np.asarray(indices, dtype=np.int64)
                if indices.ndim != 1 or np.any(indices < 0) or np.any(indices >= self._stroke.values.size):
                    raise ValueError("Effect indices must address the original mask grid")
                self._apply_edit_indices(indices, resolver)
                bytes_per_voxel = 8 + 2 * self._stroke.values.dtype.itemsize
                if len(self._stroke.touched) * bytes_per_voxel > self.HISTORY_BYTES:
                    raise ValueError("This edit exceeds the 256 MiB undo budget; use a smaller region")
            return len(self._stroke.touched)
        except Exception:
            self.cancel_stroke()
            raise

    def finish_stroke(self):
        draft = self._stroke
        if draft is None:
            return
        if draft.computing:
            raise ValueError("Wait for the effect preview before applying")
        if draft.cancel_event is not None and draft.cancel_event.is_set():
            self.cancel_stroke()
            raise ValueError("Effect cancelled; committed segmentation is unchanged")
        indices = (draft.touched if isinstance(draft.touched, np.ndarray)
                   else np.array(sorted(draft.touched), dtype=np.int64))
        after = replace(draft.original, values=readonly(draft.values))
        self._stroke = None
        if len(indices):
            try:
                description = draft.description or ("Eraser stroke" if draft.erase else "Brush stroke")
                self._record(draft.original, after, indices, description, draft.identity,
                             prepared=draft.prepared_changes)
            except Exception:
                self.edited()
                raise
        else:
            self.edited()

    def cancel_stroke(self):
        self._contour_draft = None
        if self._stroke is not None:
            if self._stroke.cancel_event is not None:
                self._stroke.cancel_event.set()
            self._stroke = None
            self.edited()

    def reserve_effect(self, target, *, erase, description):
        """Reserve the single draft owner without copying a volume on the GUI thread."""
        from threading import Event
        self.cancel_stroke()
        item, label = self.label()
        if self.is_read_only_mask(item.segmentation_id):
            raise ValueError('Reference-only segmentation cannot be edited')
        if label.locked or not label.visible:
            raise ValueError("Show and unlock the selected segment before editing")
        axis, index = (-1,-1) if getattr(target,'footprint',None) is not None else native_slice(item, target.source_plane)
        self._stroke = Stroke(self._selected, target, item, item.values, axis, index, .05,
                              bool(erase), description=description, touched=np.empty(0, np.int64),
                              effect=True, computing=True, cancel_event=Event(),starting_revision=self.revision)
        self.edited()
        return self._stroke

    def effect_locks(self, original, resolver):
        """Snapshot reviewed lock fields; no service access is needed in the worker."""
        from piriview.segmentation.effects import LockField
        fields = []
        for other in self.maps():
            labels = tuple(label.value for label in other.labels if label.locked)
            if not labels:
                continue
            transform = np.eye(4)
            if other.segmentation_id != original.segmentation_id:
                mapping = self.mapping(other, original.target_dataset_id, resolver)
                if mapping.transform is None:
                    continue
                inverse = mapping.transform.inverse()
                transform[:3, :3] = np.asarray(inverse.rotation).reshape(3, 3)
                transform[:3, 3] = inverse.translation
            matrix = np.linalg.inv(other.affine) @ transform @ original.affine
            fields.append(LockField(other.values, readonly(matrix), labels))
        return tuple(fields)

    def accept_effect(self, draft, revision, result):
        if self._stroke is not draft or self.revision != revision or draft.cancel_event.is_set():
            raise ValueError("Segments changed; preview the effect again")
        if (result.values.shape != draft.original.values.shape or
                result.values.dtype != draft.original.values.dtype or
                result.indices.ndim != 1 or result.indices.dtype != np.dtype(np.int64) or
                result.indices.nbytes // 8 * (8 + 2*result.values.dtype.itemsize) > self.HISTORY_BYTES):
            raise ValueError("Invalid original-grid effect result")
        prepared = result.prepared_changes
        if prepared is not None and (prepared.source is not draft.original.values or
                                     prepared.indices is not result.indices):
            raise ValueError("Prepared Undo does not match the original segmentation")
        draft.values, draft.touched = result.values, result.indices
        draft.prepared_changes = prepared
        draft.selected_count, draft.capped = result.selected_count, result.capped
        draft.computing = False
        self.edited()

    def display_map(self, item):
        if self._stroke is not None and self._stroke.identity[0] == item.segmentation_id:
            return LabelMapPreview(**dict(vars(item), values=self._stroke.values))
        return item

    def history(self, redo=False):
        self.cancel_stroke()
        source, destination = (self._redo, self._undo) if redo else (self._undo, self._redo)
        if not source:
            return
        action = source[-1]
        if isinstance(action, EditAction) and action.identity in self._read_only_mask_ids:
            raise ValueError('Reference-only segmentation cannot be edited')
        if isinstance(action, AcceptedPredictionAction):
            updated = dict(self._maps)
            for item in action.maps:
                if redo:
                    if item.segmentation_id in updated:
                        raise ValueError('Cannot redo prediction acceptance over an existing mask')
                    updated[item.segmentation_id] = item
                else:
                    updated.pop(item.segmentation_id)
            self._maps = updated
        elif action.created is not None and not redo:
            self._maps.pop(action.identity)
        else:
            item = (replace(action.created, values=np.zeros(action.shape, dtype=action.created.values.dtype))
                    if action.created is not None else self.get(action.identity))
            values = item.values
            if len(action.indices):
                from piriview.core.snapshots import immutable_patch, immutable_patch_bytes
                from .processing_memory import require_memory
                require_memory(immutable_patch_bytes(values), "Immutable Undo/Redo result")
                values = immutable_patch(values, action.indices, action.after_values if redo else action.before_values)
            self._maps[action.identity] = replace(item, values=readonly(values), labels=action.after_labels if redo else action.before_labels,
                                                 prediction_provenance=action.after_prediction_provenance if redo else action.before_prediction_provenance)
        self._selected = action.after_selection if redo else action.before_selection
        if self._selected is not None:
            try:
                self.label()
            except (KeyError, ValueError):
                self._selected = None
        source.pop(); destination.append(action)
        self.edited()

    def calculate_elements(self):
        """Six-connected components, like the donor; physical volumes use the affine."""
        import SimpleITK as sitk
        identity, revision = self._selected, self.revision
        item, label = self.label(identity)
        from piriview.segmentation.components import connected_components
        component_image = connected_components(item.values == label.value)
        labels = sitk.GetArrayFromImage(component_image)
        statistics = sitk.LabelShapeStatisticsImageFilter()
        statistics.Execute(component_image)
        voxel_ml = abs(float(np.linalg.det(item.affine[:3, :3]))) / 1000
        elements = []
        for value in statistics.GetLabels():
            xyz = np.array(statistics.GetCentroid(value))
            centre = item.affine[:3, :3] @ xyz + item.affine[:3, 3]
            count = statistics.GetNumberOfPixels(value)
            elements.append(Element(int(value), int(count), count*voxel_ml, tuple(centre)))
        elements.sort(key=lambda element: (-element.voxels, element.value))
        if identity != self._selected or revision != self.revision:
            raise ValueError("Segments changed; refresh Elements before continuing")
        return ElementSnapshot(identity, revision, readonly(labels), tuple(elements))

    def _check_elements(self, snapshot, values):
        if snapshot is None or snapshot.identity != self._selected or snapshot.revision != self.revision:
            raise ValueError("Segments changed; refresh Elements before continuing")
        if not values or not set(values) <= {e.value for e in snapshot.elements}:
            raise ValueError("Select one or more elements")

    def validate_elements(self, snapshot, values):
        self._check_elements(snapshot, values)
        lookup = np.zeros(len(snapshot.elements) + 1, bool)
        lookup[list(values)] = True
        return lookup[snapshot.labels]

    def set_highlight(self, snapshot=None, values=()):
        self._highlight = None if snapshot is None or not values else (snapshot.identity[0], self.validate_elements(snapshot, values))
        self._cache.clear()

    def _check_elements_idle(self):
        if self.stroke is not None or self.contour_draft is not None:
            raise ValueError("Finish or cancel the stroke, contour or pending preview before changing Elements")

    def element_destinations(self, source_id):
        self._check_elements_idle()
        item, label = self.label()
        if self.is_read_only_mask(item.segmentation_id):
            raise ValueError("Reference-only segmentation cannot be edited")
        if label.locked:
            raise ValueError("Unlock the source segment before changing Elements")
        associated = item.labels_for(source_id)
        if label not in associated:
            raise ValueError("The source segment is not associated with the active series")
        return tuple(other for other in associated if other.value != label.value and not other.locked)

    def change_elements(self, snapshot, values, name=None, *, destination=None, source_id=None):
        self._check_elements_idle()
        self._check_elements(snapshot, values)
        item, label = self.label()
        candidates = self.element_destinations(source_id or item.target_dataset_id)
        labels = item.labels
        selected = self._selected
        new_value = 0
        if destination is not None:
            if name is not None:
                raise ValueError("Choose either a new segment or an existing destination")
            target = next((other for other in candidates
                           if (item.segmentation_id, other.label_id) == destination), None)
            if target is None:
                raise ValueError("Choose a different, unlocked destination associated with this series")
            new_value = target.value
        elif name is not None:
            if not name.strip() or len(labels) >= 4096:
                raise ValueError("Enter a segment name; at most 4096 labels are supported")
            used = {x.value for x in labels}
            new_value = next(v for v in range(1, len(used)+2) if v not in used)
            color = label_color(new_value)
            labels += (SegmentLabel(new_value, name.strip(), color, created_by=self.new_attribution(), origin='derived'),)
            selected = (item.segmentation_id, new_value)
        pixels, indices = _patch_elements(snapshot, values, item.values, label.value, new_value, self.HISTORY_BYTES)
        self._check_elements(snapshot, values)
        self.element_destinations(source_id or item.target_dataset_id)
        self._record(item, replace(item, values=pixels, labels=labels), indices,
                     "Move elements" if new_value else "Delete elements", selected)
