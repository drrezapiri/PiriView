"""Source-bound setup using existing associations, registry and request builders."""
from dataclasses import dataclass, replace
from piriview.app.statistics import source_ids, selected_metrics, clinical_bindings
from piriview.app.statistics_selection import explicit_bindings
from piriview.measurements.models import RoiAnnotation
from piriview.quantification.registry import definitions, STANDARD_PET_METRICS
from piriview.quantification.clinical import ClinicalOptions
from piriview.core.quantities import value_unit_label


@dataclass(frozen=True)
class SetupRegions:
    segments: tuple
    rois: tuple
    preferred_segment: tuple | None
    preferred_roi: str | None


def comparison_sources(imaging, source_id):
    """Eligible original scalar peers of the region anchor, never guessed links."""
    from piriview.imaging.models import LoadedImageDataset
    anchor = imaging.reference_id(source_id) if source_id else None
    if not anchor:
        return ()
    primary = source_ids(imaging, source_id)
    result = []
    for descriptor in imaging.series():
        identity = descriptor.dataset_id
        source = imaging.loaded_dataset(identity)
        if identity in primary or not isinstance(source, LoadedImageDataset):
            continue
        if imaging.image_coordinate_mapping(anchor, identity).transform is None:
            continue
        result.append((identity, f"{source.description} · {value_unit_label(source.value_semantics)}"))
    return tuple(result)


def regions_for(imaging, segmentation, measurements, source_id):
    reference = imaging.reference_id(source_id) if source_id else None
    segments = tuple(((item.segmentation_id, label.value), f'{item.name} · {label.name}')
        for item in segmentation.maps() for label in item.labels_for(reference)) if reference else ()
    rois = tuple((item.annotation_id, item.name) for item in measurements.records()
        if isinstance(item, RoiAnnotation) and item.source_id == reference
        and item.view is not None and item.view.display is not None) if reference else ()
    segment = segmentation.selected if segmentation.selected in dict(segments) else None
    roi = measurements.selected_id if measurements.selected_id in dict(rois) else None
    return SetupRegions(segments, rois, segment, None if segment else roi)


def metric_profile(source):
    calibration = getattr(source, 'quantitative_calibration', None)
    modality = str(getattr(source, 'modality', '')).upper()
    if modality == 'CT':
        return 'ct'
    if calibration and calibration.kind == 'pet_suvbw':
        return 'pet_suv'
    if modality in ('PT', 'PET'):
        return 'pet_activity' if source.value_semantics.unit_code != 'source_value' else 'pet_image'
    if modality == 'CT' or calibration and calibration.kind == 'ct_hu':
        return 'ct'
    return 'generic'


def metric_choices(source, scope):
    """Filter the authoritative registry by scope and quantitative evidence."""
    if source is None:
        return ()
    calibration = source.quantitative_calibration
    modality = str(source.modality or '').upper()
    scope = 'measurement_plane' if scope == 'oblique_plane' else scope
    result = []
    for metric in definitions():
        if scope not in metric.scopes:
            continue
        if metric.family == 'pet' and (modality == 'CT' or not calibration or calibration.kind != 'pet_suvbw'):
            continue
        if metric.metric_id in ('pet_mtv_ml', 'pet_tlg') and calibration.tracer != 'FDG':
            continue
        if metric.family == 'ct' and (modality in ('PT', 'PET') or not calibration or calibration.kind != 'ct_hu'):
            continue
        result.append(metric.metric_id)
    return tuple(result)


def default_metrics(source, scope, preferences):
    allowed = metric_choices(source, scope)
    saved = dict(preferences.statistics_setup_metrics).get(metric_profile(source) + ':' + scope)
    if saved is not None:
        return tuple(k for k in saved if k in allowed)
    common = ('mean', 'median', 'sd_population', 'minimum', 'maximum', 'volume_mm3', 'area_mm2')
    if metric_profile(source) == 'pet_suv':
        common = (*STANDARD_PET_METRICS[:3], 'volume_mm3', 'area_mm2')
    return tuple(k for k in common if k in allowed)


def setup_bindings(imaging, segmentation, measurements, source_id, segments, rois,
                   kind, plane, component_metrics, options=ClinicalOptions(), *, compare_with=()):
    if source_id is None:
        raise ValueError('Select a source')
    available = regions_for(imaging, segmentation, measurements, source_id)
    ids = source_ids(imaging, source_id)
    if (type(compare_with) is not tuple or len(compare_with) != len(set(compare_with))
            or not set(compare_with) <= set(dict(comparison_sources(imaging, source_id)))):
        raise ValueError('Comparison sources changed or lack an approved coordinate mapping')
    ids = (*ids, *compare_with)
    if len(ids) > 8:
        raise ValueError('Choose at most 8 original sources')
    metrics = dict(component_metrics)
    if set(metrics) != set(ids):
        raise ValueError('Source components changed; review metrics')
    if not any(metrics.values()):
        raise ValueError('Select a metric')
    if kind == 'measurement':
        if not rois or len(rois) != len(set(rois)) or not set(rois) <= set(dict(available.rois)):
            raise ValueError('Select associated ROIs')
    elif not segments or len(segments) != len(set(segments)) or not set(segments) <= set(dict(available.segments)):
        raise ValueError('Select associated segments')
    if kind == 'oblique_plane' and (plane is None or plane.reference_id != imaging.reference_id(source_id)):
        raise ValueError('Capture a slice from this source')
    selected_ids = tuple(i for i in ids if metrics[i])
    from piriview.imaging.calibration import calibration_matches_modality
    for identity in selected_ids:
        source = imaging.loaded_dataset(identity)
        if not calibration_matches_modality(source.modality, source.quantitative_calibration):
            raise ValueError('Calibration mismatch: review Quantitative calibration for ' + source.description)
    if kind == 'measurement':
        bindings = tuple(b for roi in rois for b in explicit_bindings(imaging, segmentation, measurements,
            (), selected_ids, kind, measurement_id=roi))
    else:
        bindings = explicit_bindings(imaging, segmentation, measurements, segments, selected_ids, kind, plane=plane)
    if len(bindings) > 256:
        raise ValueError('At most 256 source/region combinations')
    union = tuple(dict.fromkeys(k for i in selected_ids for k in metrics[i]))
    bindings = selected_metrics(bindings, union)
    bindings = clinical_bindings(imaging, bindings, options)
    result = []
    for binding in bindings:
        scope = kind
        if kind == 'measurement':
            item = measurements.acquire_quantitative_snapshot(binding.measurement_id, measurements.revision).item
            scope = 'measurement_plane' if item.view.display.slab_mode == 'Off' else 'measurement_slab'
        allowed = metric_choices(imaging.loaded_dataset(binding.dataset_id), scope)
        keys = metrics[binding.dataset_id]
        if any(k not in allowed for k in keys):
            raise ValueError('Metric is unavailable for this source or region extent')
        from piriview.quantification.models import MetricRequest
        from piriview.quantification.registry import FILTERED_METRICS
        bounds = (options.primary_range if binding.dataset_id == ids[0] else
                  options.secondary_range if len(ids) > 1 and binding.dataset_id == ids[1] else None)
        if any(k in FILTERED_METRICS for k in keys) and bounds is None:
            if binding.dataset_id not in ids[:2]:
                raise ValueError('Optional range controls support the first two sources; run this source separately for filtered results')
            raise ValueError('Set the selected source range in Details / Debug')
        # The result must retain calibration even when only basic metrics were
        # selected: recorded histograms still need their original SUV scale.
        from piriview.quantification.clinical import ClinicalSampling
        clinical = ClinicalSampling(options, imaging.loaded_dataset(binding.dataset_id).quantitative_calibration, bounds)
        result.append(replace(binding, clinical=clinical, volume=replace(binding.volume, metrics=tuple(MetricRequest(k) for k in keys))))
    return tuple(result)


def validate_setup(imaging, segmentation, measurements, bindings):
    """Metadata-only preflight using the same immutable owners as submission."""
    from piriview.quantification.adapters import OwnerInputs
    from piriview.quantification.scopes import validate_binding
    from piriview.quantification.models import Limits
    for binding in OwnerInputs(imaging, segmentation, measurements).capture(bindings):
        validate_binding(binding, Limits())
