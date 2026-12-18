"""UI-neutral choices for the first native whole-volume Statistics palette."""
from dataclasses import dataclass, replace
from hashlib import sha256

from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.models import LoadedImageDataset
from piriview.quantification.models import MetricRequest, VolumeSpec
from piriview.quantification.registry import SCOPED_METRICS, VOLUME_METRICS
from piriview.quantification.runs import BindingRequest, HistogramSpec, Scope
from piriview.core.quantities import value_unit_label


@dataclass(frozen=True)
class RegionChoice:
    segmentation_id: str
    label_value: int
    title: str
    source_id: str | None


@dataclass(frozen=True)
class SourceChoice:
    dataset_id: str | None
    title: str
    unit_label: str


@dataclass(frozen=True)
class StatisticsChoices:
    regions: tuple[RegionChoice, ...]
    preferred_region: tuple[str, int] | None


def _key(prefix, *parts):
    value = "\0".join(str(part) for part in parts).encode("utf-8")
    return prefix + ":" + sha256(value).hexdigest()


def _active_sources(imaging, navigation):
    cell_id = navigation.active_cell_id()
    context = navigation.context(cell_id) if cell_id is not None else None
    dataset_id = str((context or {}).get("dataset_id", ""))
    descriptor = imaging.series_by_id(dataset_id)
    if isinstance(descriptor, FusionSeriesDescriptor):
        return (descriptor.base_dataset_id, descriptor.overlay_dataset_id)
    return (dataset_id,) if dataset_id else ()


def choices(imaging, segmentation, navigation):
    active = _active_sources(imaging, navigation)
    selected = segmentation.selected
    regions = []
    for item in segmentation.maps():
        loaded = imaging.loaded_dataset(item.target_dataset_id)
        source_id = item.target_dataset_id if isinstance(loaded, LoadedImageDataset) else None
        for label in item.labels:
            title = f"{item.name} · {label.value}: {label.name}"
            regions.append(RegionChoice(item.segmentation_id, label.value, title, source_id))
    preferred = None
    identities = {(item.segmentation_id, item.label_value) for item in regions}
    if selected in identities:
        preferred = selected
    else:
        preferred = next(((item.segmentation_id, item.label_value) for item in regions
                          if item.source_id in active), None)
    if preferred is None and regions:
        preferred = (regions[0].segmentation_id, regions[0].label_value)
    return StatisticsChoices(tuple(regions), preferred)


def sources(imaging, segmentation, segmentation_id, label_value, navigation):
    item, _ = segmentation.label((segmentation_id, label_value))
    result = [SourceChoice(None, "Geometry only (mask)", "No image values")]
    for descriptor in imaging.series():
        loaded = imaging.loaded_dataset(descriptor.dataset_id)
        if not isinstance(loaded, LoadedImageDataset):
            continue
        mapping = segmentation.mapping(item, loaded.dataset_id, imaging.image_coordinate_mapping)
        if mapping.transform is None:
            continue
        result.append(SourceChoice(loaded.dataset_id, f"{loaded.modality or 'Image'} · {descriptor.description or 'Unnamed source'}",
                                   value_unit_label(loaded.value_semantics) + " · " + mapping.description))
    preferred = item.target_dataset_id if any(r.dataset_id == item.target_dataset_id for r in result) else None
    active = _active_sources(imaging, navigation)
    if len(active) == 2:
        cell = navigation.active_cell_id()
        fusion_id = navigation.context(cell)["dataset_id"]
        result.insert(0, SourceChoice(fusion_id, "Fusion · primary + secondary", "Each original source is measured separately"))
        preferred = fusion_id
    return tuple(result), preferred


def source_ids(imaging, dataset_id):
    descriptor = imaging.series_by_id(dataset_id) if dataset_id else None
    if isinstance(descriptor, FusionSeriesDescriptor):
        return descriptor.base_dataset_id, descriptor.overlay_dataset_id
    return (dataset_id,)


def binding(imaging, segmentation, segmentation_id, label_value, dataset_id):
    item, _ = segmentation.label((segmentation_id, label_value))
    if dataset_id is not None:
        loaded = imaging.loaded_dataset(dataset_id)
        if not isinstance(loaded, LoadedImageDataset):
            raise ValueError("Open the original scalar source before calculating")
        semantics = loaded.value_semantics
        source_key = _key("source", dataset_id)
        histogram = HistogramSpec()
    else:
        from piriview.core.quantities import ValueSemantics
        semantics, source_key, histogram = ValueSemantics(), None, None
    spec = VolumeSpec(_key("region", segmentation_id, label_value), label_value,
                      source_key, metrics=tuple(MetricRequest(key) for key in VOLUME_METRICS),
                      semantics=semantics)
    spatial = spatial_sampling(imaging, segmentation, item, dataset_id)
    if spatial:
        spec = replace(spec, sampling_policy="mapped_linear_v1")
    return (BindingRequest(spec, segmentation_id, dataset_id, histogram, spatial=spatial),)


def spatial_sampling(imaging, segmentation, item, dataset_id, *, plane_shape=(), force=False):
    from piriview.quantification.spatial import SpatialSampling
    from piriview.quantification.models import Grid
    from piriview.quantification.engine import same_grid
    from piriview.imaging.transforms import RigidTransform
    region_grid = Grid(item.values.shape, tuple(float(v) for v in item.affine.flat))
    transform, basis = RigidTransform(), "Ready: native mask grid"
    if dataset_id:
        mapping = segmentation.mapping(item, dataset_id, imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError("Review the coordinate relationship before calculating on this source")
        transform, basis = mapping.transform, mapping.description
        source = imaging.acquire_quantitative_snapshot(dataset_id, imaging.catalog_revision)
        if not force and not plane_shape and dataset_id == item.target_dataset_id and same_grid(region_grid, Grid(source.values.shape, source.affine)):
            return None
    elif not plane_shape:
        return None
    return SpatialSampling(item.target_dataset_id, transform.rotation, transform.translation, basis, region_grid, plane_shape)


def current_plane_bindings(imaging, segmentation, navigation, selected, dataset_id):
    from piriview.imaging.oblique import plane_geometry
    cell = navigation.active_cell_id()
    context = navigation.context(cell) if cell is not None else None
    if not context or context.get("slab_mode", "Off") != "Off":
        raise ValueError("Select an image plane with Slab off for current-plane statistics")
    reference = imaging.reference_id(context.get("dataset_id", ""))
    if not isinstance(imaging.loaded_dataset(reference), LoadedImageDataset):
        raise ValueError("Select a loaded scalar image view")
    if context["orientation"] == "oblique":
        # Render context serializes the stack; Nav2 owns the typed definition.
        stack = navigation.state(cell).oblique
        if stack is None:
            raise ValueError("Missing oblique plane definition")
        plane, shape = plane_geometry(stack, context["slice"]), stack.shape
    else:
        view = imaging.plane(reference, context["orientation"], context["slice"])
        plane, shape = view.geometry, view.pixels.shape
    result = []
    for seg_id, label in selected:
        item = segmentation.get(seg_id)
        mapping = segmentation.mapping(item, reference, imaging.image_coordinate_mapping)
        if mapping.transform is None:
            raise ValueError("Review the plane-to-segmentation relationship first")
        physical = mapping.transform.inverse().plane(plane)
        spatial = spatial_sampling(imaging, segmentation, item, dataset_id, plane_shape=shape)
        from piriview.quantification.runs import digest
        scope_id = "plane:" + digest((seg_id, physical.origin, physical.row_step, physical.column_step, shape))
        scope = Scope(scope_id, "oblique_plane", plane_origin_lps_mm=tuple(float(v) for v in physical.origin),
                      row_step_mm=tuple(float(v) for v in physical.row_step), column_step_mm=tuple(float(v) for v in physical.column_step),
                      sampling_method="mapped_linear_v1")
        request = binding(imaging, segmentation, seg_id, label, dataset_id)[0]
        result.append(replace(request, spatial=spatial, scope=scope,
            volume=replace(request.volume, scope_id=scope_id, sampling_policy="mapped_linear_v1",
                           metrics=tuple(MetricRequest(k) for k in SCOPED_METRICS))))
    return tuple(result)


def analysis_bindings(imaging, segmentation, navigation, selected, dataset_id,
                      kind="volume", *, axis="z", first=0, last=0):
    """Resolve current Nav2 once; retain explicit native indices in each request.

    Slice-range indices are zero-based, inclusive, and supplied by the UI. They
    select original planes, not a displayed slab or a reconstructed oblique grid.
    """
    ids = source_ids(imaging, dataset_id)
    if len(ids) > 1:
        combined=tuple(b for identity in ids for b in analysis_bindings(imaging, segmentation, navigation,
            selected, identity, kind, axis=axis, first=first, last=last))
        return fusion_sampling(imaging,segmentation,combined)
    if not selected or len(selected) != len(set(selected)) or len(selected) > 256:
        raise ValueError("Select 1–256 distinct segments")
    if kind == "oblique_plane":
        return current_plane_bindings(imaging, segmentation, navigation, selected, dataset_id)
    if kind not in ("volume", "native_slice", "native_stack"):
        raise ValueError("Unsupported analysis scope")
    if kind == "native_slice" and navigation is not None:
        cell = navigation.active_cell_id()
        context = navigation.context(cell) if cell is not None else None
        if not context or context.get("orientation") not in ("axial", "coronal", "sagittal"):
            raise ValueError("Select a native axial, coronal or sagittal image view")
        if context.get("slab_mode", "Off") != "Off":
            raise ValueError("Turn Slab off for current native-slice statistics; use Slice range for a stack")
        active = imaging.reference_id(context.get("dataset_id", ""))
        for seg_id, _ in selected:
            item = segmentation.get(seg_id)
            if active == item.target_dataset_id:
                from piriview.quantification.models import Grid
                from piriview.quantification.engine import same_grid
                source = imaging.acquire_quantitative_snapshot(active, imaging.catalog_revision)
                if not same_grid(Grid(item.values.shape, tuple(float(v) for v in item.affine.flat)), Grid(source.values.shape, source.affine)):
                    raise ValueError("Image and mask use different grids; choose Current image plane")
            if active not in (item.target_dataset_id, item.native_view_id):
                raise ValueError("The active view must show the selected segment's native source or mask")
        axis = {"axial": "z", "coronal": "y", "sagittal": "x"}[context["orientation"]]
        first = last = context["slice"]
    if kind == "native_slice" and navigation is None:
        last = first
    if kind != "volume":
        if axis not in ("x", "y", "z") or type(first) is not int or type(last) is not int or not 0 <= first <= last:
            raise ValueError("Choose a valid inclusive native slice range")
        count = 1 if kind == "native_slice" else last-first+2
        if count * len(selected) > 256:
            raise ValueError("At most 256 region/scope combinations per calculation; select fewer slices or segments")
    result = []
    for seg_id, label in selected:
        request = binding(imaging, segmentation, seg_id, label, dataset_id)[0]
        if kind == "volume":
            result.append(replace(request, histogram=request.histogram if len(selected) == 1 else None))
            continue
        item = segmentation.get(seg_id)
        if last >= item.values.shape["zyx".index(axis)]:
            raise ValueError("Slice range is outside the original mask grid")
        indices = tuple(range(first, last+1))
        ranges = (("native_slice", indices),) if kind == "native_slice" else (
            ("native_stack", indices), *(("native_slice", (i,)) for i in indices))
        for scope_kind, scope_indices in ranges:
            scope_id = _key("scope", seg_id, scope_kind, axis, scope_indices[0], scope_indices[-1])
            scope = Scope(scope_id, scope_kind, axis, scope_indices)
            spec = replace(request.volume, scope_id=scope_id,
                           metrics=tuple(MetricRequest(key) for key in SCOPED_METRICS))
            result.append(replace(request, volume=spec, scope=scope,
                                  histogram=request.histogram if kind == "native_slice" and len(selected) == 1 else None))
    return tuple(result)


def measurement_choices(measurements):
    from piriview.measurements.models import RoiAnnotation
    return tuple((item.annotation_id, f"{item.name} · {item.kind} · saved reference") for item in measurements.records()
                 if isinstance(item, RoiAnnotation) and item.view is not None and item.view.display is not None)


def measurement_sources(imaging, measurements, annotation_id, navigation=None):
    if not annotation_id:
        return (), None
    item = measurements.acquire_quantitative_snapshot(annotation_id, measurements.revision).item
    options = []
    for descriptor in imaging.series():
        source = imaging.loaded_dataset(descriptor.dataset_id)
        if not isinstance(source, LoadedImageDataset):
            continue
        if descriptor.dataset_id != item.source_id and item.view.display.slab_mode != "Off":
            continue
        mapping = imaging.image_coordinate_mapping(item.source_id, descriptor.dataset_id)
        if mapping.transform is not None:
            options.append(SourceChoice(descriptor.dataset_id, f"{source.modality or 'Image'} · {descriptor.description}",
                                        value_unit_label(source.value_semantics) + " · " + mapping.description))
    preferred=item.source_id
    if navigation is not None and len(_active_sources(imaging,navigation))==2 and item.view.display.slab_mode=='Off':
        fusion_id=navigation.context(navigation.active_cell_id())["dataset_id"]
        options.insert(0,SourceChoice(fusion_id,'Fusion · primary + secondary','Each original source is measured separately'))
        preferred=fusion_id
    return tuple(options), preferred


def measurement_binding(imaging, measurements, annotation_id, dataset_id=None):
    ids = source_ids(imaging, dataset_id)
    if len(ids) > 1:
        combined=tuple(b for identity in ids for b in measurement_binding(imaging, measurements, annotation_id, identity))
        return fusion_sampling(imaging,None,combined)
    from piriview.quantification.measurement import measurement_scope
    item = measurements.acquire_quantitative_snapshot(annotation_id, measurements.revision).item
    dataset_id = dataset_id or item.source_id
    source = imaging.loaded_dataset(dataset_id)
    if not isinstance(source, LoadedImageDataset):
        raise ValueError("Open the ROI's original scalar image before calculating")
    scope = measurement_scope(item)
    spatial = None
    if dataset_id != item.source_id:
        from piriview.quantification.spatial import SpatialSampling
        mapping = imaging.image_coordinate_mapping(item.source_id, dataset_id)
        if mapping.transform is None:
            raise ValueError("Review the ROI-to-source coordinate relationship first")
        if item.view.display.slab_mode != "Off":
            raise ValueError("Mapped ROI statistics require a saved single-plane ROI; slab ROIs use their saved source")
        spatial = SpatialSampling(item.source_id, mapping.transform.rotation, mapping.transform.translation, mapping.description)
    spec = VolumeSpec(_key("measurement", annotation_id), 1, _key("source", dataset_id),
                      scope_id=scope.scope_id, metrics=tuple(MetricRequest(k) for k in SCOPED_METRICS),
                      semantics=source.value_semantics, sampling_policy="mapped_linear_v1" if spatial else "native_exact")
    return (BindingRequest(spec, None, dataset_id, measurement_id=annotation_id, spatial=spatial),)


def apply_preset(bindings, include_dimensions=True, preset=None, *, include_distribution=False, histogram_bins=64, histogram_normalization="count"):
    """Apply only declared calculation settings, never stored patient selections."""
    from piriview.quantification.registry import DIMENSION_METRICS, DISTRIBUTION_METRICS
    bindings = tuple(replace(b, histogram=replace(b.histogram, bin_count=histogram_bins,
                      normalization=histogram_normalization)) if b.histogram else b for b in bindings)
    if include_distribution:
        histogram = HistogramSpec(mode="shared_equal_width" if len(bindings)>1 else "auto_equal_width",
                                  bin_count=histogram_bins, normalization=histogram_normalization)
        bindings = tuple(replace(b, volume=replace(b.volume, metrics=tuple(dict.fromkeys(
            (*b.volume.metrics, *(MetricRequest(k) for k in DISTRIBUTION_METRICS))))),
            histogram=histogram if b.dataset_id else None) for b in bindings)
    bindings = tuple(replace(b, volume=replace(b.volume, metrics=tuple(m for m in b.volume.metrics
        if include_dimensions or m.metric_id not in DIMENSION_METRICS)),
        preset_id=preset.preset_id if preset else None, preset_version=preset.version if preset else None)
        for b in bindings)
    if len({b.dataset_id for b in bindings})>1:
        bindings=tuple(replace(b,histogram=replace(b.histogram,mode="per_source_equal_width")) if b.histogram else b for b in bindings)
    return bindings


def selected_metrics(bindings, metric_ids, preset=None):
    """Explicit per-run selection; old project presets retain their original pack."""
    from piriview.quantification.registry import validate_metric_selection
    if preset and preset.metric_ids is None:
        return apply_preset(bindings, preset.include_dimensions, preset,
            include_distribution=preset.include_distribution, histogram_bins=preset.histogram_bins,
            histogram_normalization=preset.histogram_normalization)
    ids = validate_metric_selection(preset.metric_ids if preset else metric_ids)
    histogram = HistogramSpec(mode="per_source_equal_width" if len({b.dataset_id for b in bindings})>1 else "shared_equal_width" if len(bindings)>1 else "auto_equal_width",
        bin_count=preset.histogram_bins if preset else 64,
        normalization=preset.histogram_normalization if preset else "count")
    return tuple(replace(b, volume=replace(b.volume, metrics=tuple(MetricRequest(k) for k in ids)),
        histogram=histogram if b.dataset_id else None,
        preset_id=preset.preset_id if preset else None, preset_version=preset.version if preset else None)
        for b in bindings)


def clinical_bindings(imaging, bindings, options, extra_metrics=(), *, automatic_pet=False):
    from piriview.quantification.clinical import ClinicalSampling
    from piriview.quantification.registry import CLINICAL_METRICS, FILTERED_METRICS, STANDARD_PET_METRICS
    ids = tuple(dict.fromkeys(b.dataset_id for b in bindings))
    calibrations = {identity: getattr(imaging.loaded_dataset(identity), 'quantitative_calibration', None) if identity else None for identity in ids}
    if automatic_pet and any(c and c.kind == 'pet_suvbw' for c in calibrations.values()):
        extra_metrics = (*extra_metrics, *STANDARD_PET_METRICS)
    if options.primary_range or options.secondary_range:
        extra_metrics = (*extra_metrics, *FILTERED_METRICS)
    result=[]
    for binding in bindings:
        metrics=tuple(dict.fromkeys((*binding.volume.metrics,*(MetricRequest(k) for k in extra_metrics))))
        clinical=None
        if any(m.metric_id in CLINICAL_METRICS for m in metrics):
            dataset=imaging.loaded_dataset(binding.dataset_id) if binding.dataset_id else None
            bounds = options.primary_range if binding.dataset_id == ids[0] else options.secondary_range if len(ids)>1 and binding.dataset_id == ids[1] else None
            clinical=ClinicalSampling(options,getattr(dataset,'quantitative_calibration',None), bounds)
        result.append(replace(binding,volume=replace(binding.volume,metrics=metrics),clinical=clinical))
    return tuple(result)


def fusion_sampling(imaging, segmentation, bindings):
    """Freeze a separate reviewed mapping for each fusion layer, even identity.

    A shared physical scope then has one consistent recorded sampling method.
    """
    from piriview.quantification.spatial import SpatialSampling
    result=[]
    for b in bindings:
        if b.spatial is None:
            if b.measurement_id:
                mapping=imaging.image_coordinate_mapping(b.dataset_id,b.dataset_id)
                spatial=SpatialSampling(b.dataset_id,mapping.transform.rotation,mapping.transform.translation,"Ready: reference image or native mask grid")
            else:
                spatial=spatial_sampling(imaging,segmentation,segmentation.get(b.segmentation_id),b.dataset_id,force=True)
            b=replace(b,spatial=spatial,volume=replace(b.volume,sampling_policy='mapped_linear_v1'))
        result.append(b)
    return tuple(result)
