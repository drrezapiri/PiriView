"""Label ownership, metadata and nearest-neighbour sampling. No UI state."""
from collections import OrderedDict
from dataclasses import replace
import colorsys

import numpy as np

from piriview.segmentation.label_metadata import read_label_metadata
from piriview.segmentation.models import LabelMap, LabelPlane, SegmentLabel
from piriview.imaging.coordinate_mapping import CoordinateMapping
from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.editing import EditingMixin
from piriview.segmentation.arrays import label_values, label_dtype
from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION, UserIdentity


def import_labels(volume, target_id: str, association: str, *, geometry_provenance=None) -> tuple[LabelMap, tuple[str, ...]]:
    pixels = volume.pixels
    if not volume.can_segment:
        raise ValueError("Segmentation requires a scalar volume with a spatial affine")
    actual = label_values(pixels)
    sidecar = read_label_metadata(volume.descriptor.source_path)
    warnings = sidecar.warnings
    embedded = {value: (name, color, visible, locked)
                for value, name, color, visible, locked in volume.label_info}
    metadata = {**embedded, **sidecar.labels}
    if not warnings and not metadata and volume.descriptor.source_format == "nifti":
        warnings = ("No readable label metadata found. Using the filename and numerical label names.",)
    unique = sorted(actual | (set(metadata) - {0}))
    if len(unique) == 0:
        raise ValueError("Segmentation contains only background (label 0)")
    if len(unique) > 4096:
        raise ValueError("More than 4096 labels; this may be an intensity image or probability map")
    labels = []
    for value in unique:
        value = int(value)
        color = tuple(round(v * 255) for v in colorsys.hsv_to_rgb((value * .61803398875) % 1, .7, 1))
        name, saved_color, visible, locked = metadata.get(value, (f"Label {value}", None, True, False))
        identity = {'label_id': sidecar.identities[value]} if value in sidecar.identities else {}
        labels.append(SegmentLabel(value, name, saved_color or color, visible, locked, origin='imported', **identity))
    dtype = label_dtype(unique)
    if pixels.dtype.kind == 'f':
        # Round in bounded chunks; never create a volume-sized float64/int64 temporary.
        from piriview.segmentation.arrays import chunks
        values = np.empty(pixels.shape, dtype=dtype)
        flat = values.reshape(-1)
        start = 0
        for block in chunks(pixels):
            flat[start:start + block.size] = np.rint(block)
            start += block.size
    else:
        values = np.ascontiguousarray(pixels, dtype=dtype)
    values.flags.writeable = False
    return LabelMap("seg:" + volume.descriptor.dataset_id, volume.descriptor.source_path,
        sidecar.name or volume.descriptor.description, values, volume.affine, target_id, tuple(labels), association,
        geometry_provenance=geometry_provenance), warnings


def sample_labels(labelmap: LabelMap, plane, shape: tuple[int, int]) -> np.ndarray:
    """Sample voxel centres in physical coordinates, never interpolate labels."""
    rows, columns = np.indices(shape, dtype=float)
    points = (np.asarray(plane.origin) + rows[..., None]*plane.row_step
              + columns[..., None]*plane.column_step)
    return sample_label_points(labelmap, points)


def sample_label_points(labelmap: LabelMap, points, transform=None) -> np.ndarray:
    """Categorical sampling of LPS points, optionally mapped into the mask anchor.

    The same backend serves planes and nonplanar surfaces. Only bounded point
    blocks are transformed; the authoritative 3D mask is never copied.
    """
    points = np.asarray(points)
    if points.ndim < 2 or points.shape[-1] != 3:
        raise ValueError("Label sampling requires physical 3D points")
    flat = points.reshape(-1, 3)
    output = np.zeros(len(flat), dtype=np.int64)
    for start in range(0, len(flat), 32768):
        block = flat[start:start+32768]
        indices, nearest = label_point_indices(labelmap, block, transform)
        x, y, z = nearest.T
        output[indices + start] = labelmap.values[z, y, x]
    output = output.reshape(points.shape[:-1])
    output.flags.writeable = False
    return output


def label_point_indices(labelmap, points, transform=None):
    """Shared categorical half-voxel coverage and tie convention; bounded caller."""
    inverse = np.linalg.inv(labelmap.affine)
    finite = np.isfinite(points).all(axis=1)
    locations = points[finite]
    if transform is not None:
        locations = transform.points(locations)
    xyz = locations @ inverse[:3, :3].T + inverse[:3, 3]
    sizes = np.asarray(labelmap.values.shape[::-1])
    inside = np.isfinite(xyz).all(axis=1) & np.all((xyz >= -.5) & (xyz < sizes-.5), axis=1)
    nearest = np.floor(xyz[inside] + .5 + 1e-8).astype(np.int64)
    return np.flatnonzero(finite)[inside], np.clip(nearest, 0, sizes-1)


class SegmentationService(EditingMixin):
    def __init__(self, user: UserIdentity | None = None):
        self._current_user = user
        self._maps: dict[str, LabelMap] = {}
        self._read_only_mask_ids: frozenset[str] = frozenset()
        self._reference_visibility = {}
        self._cache = OrderedDict()
        self._revision = 0
        self.initialize_editing()

    def set_current_user(self, user: UserIdentity | None) -> None:
        if user is not None and not isinstance(user, UserIdentity):
            raise TypeError("Segmentation session requires a valid user")
        self._current_user = user

    def new_attribution(self):
        return Attribution.capture(self._current_user) if self._current_user is not None else LEGACY_ATTRIBUTION

    @property
    def revision(self):
        return self._revision

    def get(self, segmentation_id):
        return self._maps[segmentation_id]

    def maps(self, target_id: str | None = None) -> tuple[LabelMap, ...]:
        return tuple(item for item in self._maps.values() if target_id is None or item.labels_for(target_id)
                     or (not item.labels and target_id in {a.target_dataset_id for a in item.image_associations}))

    def set_read_only_masks(self, segmentation_ids) -> None:
        """Protect assignment source masks for this loaded viewer workspace."""
        ids = frozenset(segmentation_ids)
        if not ids <= self._maps.keys():
            raise ValueError('Reference-only segmentation is missing from the viewer')
        self.cancel_stroke()
        self._read_only_mask_ids = ids
        self._reference_visibility = {}

    def is_read_only_mask(self, segmentation_id: str) -> bool:
        return segmentation_id in self._read_only_mask_ids

    def export(self, segmentation_id, path, *, label_value=None, overwrite=False):
        if self.stroke is not None or self.contour_draft is not None:
            raise ValueError("Finish or cancel the brush stroke before exporting")
        from piriview.segmentation.exporting import export_labelmap
        return export_labelmap(self.get(segmentation_id), path, label_value=label_value, overwrite=overwrite)

    def adopt_workspace(self, staged) -> None:
        self._maps = dict(staged._maps)
        self._read_only_mask_ids = frozenset()
        self._reference_visibility = {}
        self.initialize_editing()
        self._selected = staged.selected
        self._revision += 1
        self._cache.clear()

    @staticmethod
    def validate_associations(item, associations):
        if len({a.target_dataset_id for a in associations}) != len(associations):
            raise ValueError("Each image must appear only once")
        labels = {label.value for label in item.labels}
        if any(a.label_values is not None and not set(a.label_values) <= labels for a in associations):
            raise ValueError("Association includes an unknown label")

    def set_associations(self, segmentation_id, associations):
        if self.is_read_only_mask(segmentation_id):
            raise ValueError('Reference-only segmentation cannot be edited')
        item = self.get(segmentation_id)
        self.validate_associations(item, associations)
        self.cancel_stroke()
        self._undo.clear()
        self._redo.clear()
        self._highlight = None
        self._maps[segmentation_id] = replace(item, associations=tuple(associations))
        self._revision += 1
        self._cache.clear()

    def commit(self, maps: tuple[LabelMap, ...], *, replace_workspace: bool):
        selected = self.selected if not replace_workspace else None
        updated = {} if replace_workspace else dict(self._maps)
        for item in maps:
            if type(item) is not LabelMap:
                raise ValueError("Only committed labelmaps can be adopted")
            if not replace_workspace and self.is_read_only_mask(item.segmentation_id):
                raise ValueError('Reference-only segmentation cannot be edited')
            self.validate_associations(item, item.image_associations)
            previous = updated.get(item.segmentation_id)
            if previous is None and self._current_user is not None and item.created_by.origin == "legacy":
                creator = self.new_attribution()
                labels = tuple(replace(label, created_by=creator) if label.created_by.origin == "legacy" else label
                               for label in item.labels)
                item = replace(item, labels=labels, created_by=creator)
            updated[item.segmentation_id] = (replace(previous, associations=item.image_associations,
                target_dataset_id=item.target_dataset_id, association=item.association)
                                            if previous is not None else item)
        self._maps = updated
        if replace_workspace:
            self._read_only_mask_ids = frozenset()
            self._reference_visibility = {}
        self.initialize_editing()
        self._selected = selected
        self._cache.clear()
        self._revision += 1

    def accept_prediction_maps(self, maps, expected_revision):
        """Insert all reviewed new records atomically without changing existing masks/history."""
        if expected_revision != self.revision or self.stroke is not None or self.contour_draft is not None:
            raise ValueError('Segments changed or an edit is unfinished; review acceptance again')
        if not maps or len({m.segmentation_id for m in maps}) != len(maps):
            raise ValueError('Prediction outputs are missing or duplicated')
        updated = dict(self._maps)
        for item in maps:
            if type(item) is not LabelMap or item.prediction_provenance is None:
                raise ValueError('A prepared prediction owner record is required')
            if item.segmentation_id in updated or any(
                    m.prediction_provenance is not None and
                    (m.prediction_provenance.run_id, m.prediction_provenance.output_id) ==
                    (item.prediction_provenance.run_id, item.prediction_provenance.output_id)
                    for m in updated.values()):
                raise ValueError('Prediction was already accepted; existing masks are never overwritten')
            self.validate_associations(item, item.image_associations)
            updated[item.segmentation_id] = item
        from piriview.segmentation.editing import AcceptedPredictionAction
        selected = (maps[0].segmentation_id, maps[0].labels[0].value) if maps[0].labels else self.selected
        action = AcceptedPredictionAction(tuple(maps), self.selected, selected)
        if action.bytes > self.HISTORY_BYTES:
            raise ValueError('Prediction acceptance exceeds the 256 MiB undo budget')
        self._maps = updated
        self._selected = selected
        self._undo.append(action)
        self._redo.clear()
        while len(self._undo) > self.HISTORY_STEPS or sum(a.bytes for a in self._undo) > self.HISTORY_BYTES:
            self._undo.pop(0)
        self.edited()
        return tuple(m.segmentation_id for m in maps)

    def add_snapshots(self, maps, *, expected_revision):
        """Atomically add prepared independent masks, preserving existing history.

        No signals/callbacks or image work occur here. Used as the additive peer
        of an already validated imaging catalog publication.
        """
        if expected_revision != self.revision or self.stroke is not None or self.contour_draft is not None:
            raise ValueError('Segmentation changed or editing is unfinished; create the snapshot again')
        if not maps or len({m.segmentation_id for m in maps}) != len(maps):
            raise ValueError('Prepared segmentations are missing or duplicated')
        updated = dict(self._maps)
        for item in maps:
            if type(item) is not LabelMap or item.segmentation_id in updated:
                raise ValueError('A new independent committed segmentation is required')
            self.validate_associations(item,item.image_associations)
            updated[item.segmentation_id] = item
        self._maps = updated
        self._revision += 1
        self._cache.clear()

    def quantitative_token(self, segmentation_id):
        """Monotonic storage revision, independent of palette/style/preview edits."""
        from weakref import ref
        item = self.get(segmentation_id)
        tokens = getattr(self, '_quantitative_tokens', {})
        self._quantitative_tokens = tokens
        old = tokens.get(segmentation_id)
        if old is None or old[0]() is not item.values:
            self._quantitative_clock = getattr(self, '_quantitative_clock', 0)+1
            tokens[segmentation_id] = ref(item.values), self._quantitative_clock
        for key in set(tokens)-set(self._maps): tokens.pop(key)
        return tokens[segmentation_id][1]

    def validate_deletion(self,segmentation_id,*,expected_revision=None):
        """Validate targeted whole-map deletion without cancelling any edit."""
        from .editing import AcceptedPredictionAction
        if expected_revision is not None and expected_revision!=self.revision:
            raise ValueError('Segmentation changed; review deletion again')
        if self.stroke is not None or self.contour_draft is not None:
            raise ValueError('Finish or cancel the current segmentation edit before deleting')
        item=self.get(segmentation_id)
        if self.is_read_only_mask(segmentation_id):
            raise ValueError('Reference-only segmentation cannot be deleted')
        if any(label.locked for label in item.labels):
            raise ValueError('Unlock all labels in this result before deleting it')
        self.validate_associations(item,item.image_associations)
        if any(m.segmentation_id!=segmentation_id and (m.target_dataset_id==item.native_view_id
                or any(a.target_dataset_id==item.native_view_id for a in m.image_associations)) for m in self.maps()):
            raise ValueError('Another segmentation depends on this native mask grid')
        if any(isinstance(a,AcceptedPredictionAction) and any(m.segmentation_id==segmentation_id for m in a.maps)
               for a in (*self._undo,*self._redo)):
            raise ValueError('This segmentation belongs to a compound prediction history action')
        return item

    def delete_segmentation(self,segmentation_id,*,expected_revision):
        """Irreversibly remove one reviewed map; retain unrelated Undo and Redo."""
        from .editing import EditAction
        self.validate_deletion(segmentation_id,expected_revision=expected_revision)
        keep=lambda a:not (isinstance(a,EditAction) and a.identity==segmentation_id)
        undo=[a for a in self._undo if keep(a)]
        redo=[a for a in self._redo if keep(a)]
        updated=dict(self._maps);del updated[segmentation_id]
        self._maps=updated;self._undo=undo;self._redo=redo
        if self._selected is not None and self._selected[0]==segmentation_id:self._selected=None
        self.edited()

    def check_removal_history(self, affected, removed):
        from .editing import AcceptedPredictionAction
        for action in (*self._undo, *self._redo):
            if isinstance(action, AcceptedPredictionAction) and any(
                    m.segmentation_id in affected or m.target_dataset_id in removed or
                    any(a.target_dataset_id in removed for a in m.image_associations) for m in action.maps):
                raise ValueError('A compound prediction history action depends on this series.')

    def stage_series_removal(self, deleted, shared, removed):
        affected = {m.segmentation_id for m in (*deleted, *shared)}
        def keep(action):
            created = getattr(action, 'created', None)
            return getattr(action, 'identity', None) not in affected and not (created and (
                created.target_dataset_id in removed or any(a.target_dataset_id in removed for a in created.image_associations)))
        maps = dict(self._maps)
        for mask in deleted:
            del maps[mask.segmentation_id]
        maps.update((m.segmentation_id, m) for m in shared)
        return maps, [a for a in self._undo if keep(a)], [a for a in self._redo if keep(a)]

    def publish_series_removal(self, staged):
        self._maps, self._undo, self._redo = staged
        if self._selected and self._selected[0] not in self._maps:
            self._selected = None
        self.edited()

    def acquire_quantitative_snapshot(self, segmentation_id, expected_revision, label_value):
        """Pin committed storage; brush/effect previews never enter statistics."""
        from piriview.core.snapshots import QuantitativeSnapshot
        if expected_revision != self.revision:
            raise ValueError("stale_segmentation")
        item, label = self.label((segmentation_id, label_value))
        if type(item) is not LabelMap:
            raise ValueError("quantitative_input_not_committed")
        return QuantitativeSnapshot(item.segmentation_id, self.revision, item.values,
                                    tuple(float(v) for v in item.affine.flat), item.target_dataset_id,
                                    label.name, label.created_by, last_edited_by=label.last_edited_by)

    def set_label_visible(self, segmentation_id: str, value: int, visible: bool):
        if self.is_read_only_mask(segmentation_id):
            self.label((segmentation_id, value))
            self._reference_visibility[(segmentation_id, value)] = bool(visible)
            self._cache.clear()
            return
        self.update_label((segmentation_id, value), visible=bool(visible))

    def _visible_labels(self, item, target_id):
        return tuple(replace(label, visible=self._reference_visibility.get(
            (item.segmentation_id, label.value), label.visible)) for label in item.labels_for(target_id))

    @staticmethod
    def mapping(item, target_id, resolver=None):
        if target_id in (item.target_dataset_id, item.native_view_id):
            return CoordinateMapping(RigidTransform(), "Ready: reference image or native mask grid")
        return (resolver(item.target_dataset_id, target_id) if resolver is not None else
                CoordinateMapping(None, "Pending: no approved coordinate relationship"))

    def options(self, target_id, resolver=None):
        result = []
        for item in self.maps(target_id):
            mapping = self.mapping(item, target_id, resolver)
            result.append((item.segmentation_id, item.name + (" — pending alignment" if mapping.transform is None else ""),
                           item.association + " · " + mapping.description, self._visible_labels(item, target_id), item.created_by))
        return tuple(result)

    def planes(self, target_id, plane, shape, resolver=None, *, display=None):
        if plane is None:
            return ()
        result = []
        requests = None if display is None else {r.segmentation_id: r for r in display}
        items = self.maps(target_id) if requests is None else tuple(
            self.get(identity) for identity in requests if identity in self._maps)
        for item in items:
            request = requests.get(item.segmentation_id) if requests is not None else None
            if request is not None and request.target_to_mask is not None:
                source_plane = request.target_to_mask.plane(plane)
                labels = item.labels
            else:
                mapping = self.mapping(item, target_id, resolver)
                if mapping.transform is None:
                    continue
                source_plane = mapping.transform.inverse().plane(plane)
                labels = self._visible_labels(item, target_id)
            if request is not None:
                labels = tuple(replace(label, visible=True) if request.force_visible else label
                               for label in labels if label.value in request.label_values)
            if not labels:continue
            key = (item.segmentation_id, source_plane, tuple(shape))
            if key not in self._cache:
                self._cache[key] = sample_labels(self.display_map(item), source_plane, shape)
            self._cache.move_to_end(key)
            result.append(LabelPlane(self._cache[key], labels, item.opacity))
            if (self._highlight is not None and self._highlight[0] == item.segmentation_id and self.selected is not None
                    and any(label.value == self.selected[1] for label in item.labels_for(target_id))):
                highlight = replace(item, values=self._highlight[1])
                result.append(LabelPlane(sample_labels(highlight, source_plane, shape),
                    (SegmentLabel(1, "Selected elements", (255, 255, 80)),), .8))
        while len(self._cache) > 16:
            self._cache.popitem(last=False)
        return tuple(result)

    def point_layers(self, target_id, points, geometry_key, resolver=None, *, valid=None):
        """Existing associations/styles on an exact displayed physical surface.

        geometry_key identifies an immutable reconstruction including its source,
        case and density. This shares the sixteen-entry sampling LRU with planes.
        No overlay is a persisted mask or a path/segmentation relationship.
        """
        result = []
        for item in self.maps(target_id):
            mapping = self.mapping(item, target_id, resolver)
            if mapping.transform is None:
                continue
            inverse = mapping.transform.inverse()
            key = ('points', target_id, item.segmentation_id, self.revision, inverse, geometry_key)
            if key not in self._cache:
                values = sample_label_points(self.display_map(item), points, inverse)
                if valid is not None:
                    values = np.where(valid, values, 0)
                    values.flags.writeable = False
                self._cache[key] = values
            self._cache.move_to_end(key)
            result.append(LabelPlane(self._cache[key], self._visible_labels(item, target_id), item.opacity))
        while len(self._cache) > 16:
            self._cache.popitem(last=False)
        return tuple(result)
