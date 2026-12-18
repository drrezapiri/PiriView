"""Owner-thread capture. Numerical workers receive only immutable leases."""
from dataclasses import dataclass, replace
from copy import copy
import numpy as np
from piriview.core.snapshots import QuantitativeSnapshot
from piriview.measurements.snapshots import MeasurementSnapshot
from piriview.quantification.models import CalculationError, Grid, Limits, VolumeInputs
from piriview.quantification.runs import BindingRequest


@dataclass(frozen=True)
class CapturedBinding:
    request: BindingRequest
    region: QuantitativeSnapshot | MeasurementSnapshot
    source: QuantitativeSnapshot | None
    dataset: object = None  # Private shallow snapshot for the pure saved-ROI sampler.
    original_region_grid: Grid | None = None
    original_source_grid: Grid | None = None
    original_region_owner_key: object = None
    original_source_owner_key: object = None
    scope_cropped: bool = False
    region_names: tuple[str, str] = ("", "")
    source_modality: str = ''

    def inputs(self):
        region = Grid(self.region.values.shape, self.region.affine)
        source = Grid(self.source.values.shape, self.source.affine) if self.source else None
        return VolumeInputs(self.region.values, region, self.source.values if self.source else None,
                            source, self.request.volume.source_key)

    @property
    def region_grid(self):
        return self.original_region_grid or Grid(self.region.values.shape, self.region.affine)

    @property
    def source_grid(self):
        if self.source is None:
            return None
        return self.original_source_grid or Grid(self.source.values.shape, self.source.affine)

    @property
    def stamp(self):
        return (self.original_region_owner_key or self.region.owner_key,
                self.original_source_owner_key or (self.source.owner_key if self.source else None))


def _scope_bounds(scope):
    axis = "zyx".index(scope.axis)
    bounds = [slice(None)] * 3
    bounds[axis] = slice(scope.indices[0], scope.indices[-1] + 1)
    return axis, tuple(bounds)


def _cropped_snapshot(snapshot, scope, cache):
    axis, bounds = _scope_bounds(scope)
    key = (snapshot.owner_key, axis, scope.indices[0], scope.indices[-1])
    cached = cache.get(key)
    if cached is not None:
        return cached
    affine = np.asarray(snapshot.affine, dtype=float).reshape(4, 4).copy()
    affine[:3, 3] += affine[:3, "xyz".index(scope.axis)] * scope.indices[0]
    values = np.asarray(snapshot.values[bounds])
    # Even a contiguous slice can retain the complete immutable owner backing.
    # Re-freeze exact cropped bytes so the worker lease is genuinely compact.
    values = np.frombuffer(values.tobytes(order="C"), dtype=values.dtype).reshape(values.shape)
    cropped = QuantitativeSnapshot(
        snapshot.owner_id, snapshot.revision, values,
        tuple(float(value) for value in affine.flat), snapshot.anchor_id, snapshot.name,
        snapshot.creator, snapshot.semantics, snapshot.last_edited_by,
    )
    cache[key] = cropped
    return cropped


def _compact_native_scopes(requests):
    """Compact the common one-region current-slice path without duplicate crops."""
    return (len(requests) == 1 and not requests[0].measurement_id
            and requests[0].resolved_scope.kind == "native_slice" and requests[0].spatial is None)


class OwnerInputs:
    def __init__(self, imaging, segmentation, measurements=None):
        self.imaging, self.segmentation = imaging, segmentation
        self.measurements = measurements

    @property
    def revisions(self):
        return (self.imaging.catalog_revision, self.imaging.alignment_revision, self.segmentation.revision,
                self.measurements.revision if self.measurements is not None else 0)

    def capture(self, requests, limits=Limits(), *, compact_scopes=False, enforce_resources=True):
        """O(bindings) capture with no volume scan or decode.

        All calls and owner mutations run on the application thread. Referenced
        committed bytes stay alive through worker exit, even after replacement.
        A worker may instead receive one bounded compact current-slice copy.
        """
        if not isinstance(requests, tuple) or not 1 <= len(requests) <= 256:
            raise CalculationError("binding_limit")
        if any(not isinstance(r, BindingRequest) for r in requests):
            raise CalculationError("invalid_binding")
        keys = [(r.volume.source_key, r.volume.region_key, r.volume.scope_id) for r in requests]
        if len(set(keys)) != len(keys):
            raise CalculationError("duplicate_binding")
        if any((r.preset_id, r.preset_version) != (requests[0].preset_id, requests[0].preset_version) for r in requests):
            raise CalculationError("inconsistent_preset_selection")
        if any(r.histogram != requests[0].histogram for r in requests):
            raise CalculationError("inconsistent_histogram_settings")
        if len(requests) > 1 and requests[0].histogram is not None:
            if requests[0].histogram.mode not in ("shared_equal_width", "fixed_edges", "per_source_equal_width"):
                raise CalculationError("histogram_comparison_requires_shared_bins")
            if requests[0].histogram.mode != "per_source_equal_width" and len({(r.dataset_id, r.volume.semantics) for r in requests}) != 1:
                raise CalculationError("histogram_comparison_requires_same_source")
        if sum(len(r.volume.metrics) for r in requests) > 100000:
            raise CalculationError("result_row_limit")
        revisions = self.revisions
        compact_scopes = bool(compact_scopes and _compact_native_scopes(requests))
        crop_cache = {}
        captured, arrays, sources, regions, scopes = [], {}, {}, {}, {}
        try:
            for request in requests:
                spec = request.volume
                dataset = None
                region_names = ("", "")
                if request.measurement_id:
                    if self.measurements is None:
                        raise CalculationError("measurement_owner_unavailable")
                    region = self.measurements.acquire_quantitative_snapshot(request.measurement_id, revisions[3])
                    original = self.imaging.loaded_dataset(region.anchor_id)
                    if original is None:
                        raise CalculationError("source_not_loaded")
                    # The original owner object is mutable; workers receive a
                    # separate metadata object and an isolated immutable array view.
                    dataset = copy(original)
                    dataset.volume = original.volume.view()
                else:
                    region = self.segmentation.acquire_quantitative_snapshot(
                        request.segmentation_id, revisions[2], spec.label_value)
                    owner_name = self.segmentation.get(request.segmentation_id).name
                    region_names = (owner_name, region.name)
                    region = replace(region, name=f"{owner_name} · {spec.label_value}: {region.name}")
                source = (self.imaging.acquire_quantitative_snapshot(request.dataset_id, revisions[0])
                          if request.dataset_id else None)
                original_region_grid = (Grid(region.values.shape, region.affine)
                                        if not isinstance(region, MeasurementSnapshot) else None)
                original_source_grid = Grid(source.values.shape, source.affine) if source else None
                original_region_owner_key = region.owner_key
                original_source_owner_key = source.owner_key if source else None
                if request.clinical is not None:
                    current = getattr(self.imaging.loaded_dataset(request.dataset_id), "quantitative_calibration", None) if request.dataset_id else None
                    if request.clinical.calibration != current:
                        raise CalculationError("stale_calibration")
                if source and spec.semantics != source.semantics:
                    raise CalculationError("unreviewed_source_or_semantics")
                if request.spatial is not None:
                    spatial = request.spatial
                    if region.anchor_id != spatial.anchor_id or original_region_grid != spatial.region_grid:
                        raise CalculationError("stale_spatial_region")
                    if source:
                        from piriview.imaging.transforms import RigidTransform
                        from piriview.imaging.coordinate_mapping import CoordinateMapping
                        mapping = (CoordinateMapping(RigidTransform(), "Ready: reference image or native mask grid")
                                   if region.anchor_id == source.owner_id else
                                   self.imaging.image_coordinate_mapping(region.anchor_id, source.owner_id))
                        if mapping.transform != spatial.transform or mapping.description != spatial.basis:
                            raise CalculationError("stale_spatial_mapping")
                    elif not spatial.transform.is_identity:
                        raise CalculationError("unexpected_spatial_transform")
                elif source and region.anchor_id != source.owner_id:
                    raise CalculationError("unreviewed_source_or_semantics")
                if any(len(lease.name) > 1024 for lease in (region, source) if lease is not None):
                    raise CalculationError("metadata_limit")
                source_key = (request.dataset_id, original_source_owner_key) if source else None
                region_key = (request.segmentation_id, request.measurement_id, spec.label_value, region.anchor_id)
                if spec.source_key in sources and sources[spec.source_key] != source_key:
                    raise CalculationError("ambiguous_source_key")
                if spec.region_key in regions and regions[spec.region_key] != region_key:
                    raise CalculationError("ambiguous_region_key")
                sources[spec.source_key], regions[spec.region_key] = source_key, region_key
                if compact_scopes:
                    axis, _ = _scope_bounds(request.resolved_scope)
                    positions = (region.values.size // region.values.shape[axis])
                    crop_bytes = positions * region.values.dtype.itemsize
                    if source is not None:
                        source_positions = source.values.size // source.values.shape[axis]
                        crop_bytes += source_positions * source.values.dtype.itemsize
                    compact_scopes = crop_bytes <= min(limits.max_input_bytes, 256 * 1024**2)
                    if compact_scopes:
                        region = _cropped_snapshot(region, request.resolved_scope, crop_cache)
                        source = (_cropped_snapshot(source, request.resolved_scope, crop_cache)
                                  if source is not None else None)
                for lease in (region, source):
                    if lease is None or isinstance(lease, MeasurementSnapshot):
                        continue
                    arrays[lease.storage_key] = lease.pinned_bytes
                    if enforce_resources and sum(arrays.values()) > limits.max_input_bytes:
                        raise CalculationError("resource_limit")
                if dataset is not None:
                    # Geometry-only ROI still pins the original immutable source
                    # used to resolve its saved grid; account it exactly once.
                    lease = self.imaging.acquire_quantitative_snapshot(region.anchor_id, revisions[0])
                    arrays[lease.storage_key] = lease.pinned_bytes
                    if enforce_resources and sum(arrays.values()) > limits.max_input_bytes:
                        raise CalculationError("resource_limit")
                    dataset.volume = lease.values
                binding = CapturedBinding(
                    request, region, source, dataset, original_region_grid, original_source_grid,
                    original_region_owner_key, original_source_owner_key, compact_scopes, region_names,
                    str(self.imaging.loaded_dataset(request.dataset_id).modality or '') if source else '',
                )
                from .scopes import resolved_scope
                scope = resolved_scope(binding)
                if scope.scope_id in scopes and scopes[scope.scope_id] != scope:
                    raise CalculationError("ambiguous_scope_id")
                scopes[scope.scope_id] = scope
                captured.append(binding)
        except (KeyError, ValueError) as error:
            raise CalculationError(str(error)) from error
        if self.revisions != revisions:
            raise CalculationError("stale_inputs")
        return tuple(captured)
