"""Versioned built-in metric definitions; no executable plugin discovery."""
from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDefinition:
    metric_id: str
    label: str
    definition: str
    unit_rule: str
    value_type: str = "number"
    method_version: str = "1"
    family: str = "basic"
    scopes: tuple[str, ...] = ("volume", "native_slice", "native_stack", "measurement_plane", "measurement_slab")
    missing_policy: str = "null_with_reason"
    reference_fixture_ids: tuple[str, ...] = ("STATISTICS_EXAMPLES:A", "STATISTICS_EXAMPLES:B")


_DEFINITIONS = (
    MetricDefinition("region_count", "Region positions", "All positions of the selected region", "voxel", "integer"),
    MetricDefinition("sample_count", "Covered samples", "Selected positions covered by the source", "voxel", "integer"),
    MetricDefinition("finite_count", "Finite samples", "Finite covered source samples", "voxel", "integer"),
    MetricDefinition("excluded_count", "Excluded samples", "Covered samples that are NaN or infinity", "voxel", "integer"),
    MetricDefinition("out_of_coverage_count", "Uncovered positions", "Region positions without source support", "voxel", "integer"),
    MetricDefinition("volume_mm3", "Volume", "Region count times absolute spatial affine determinant", "mm3", scopes=("volume", "native_stack")),
    MetricDefinition("mean", "Mean", "Arithmetic mean of finite samples", "source"),
    MetricDefinition("minimum", "Minimum", "Minimum finite sample", "source"),
    MetricDefinition("maximum", "Maximum", "Maximum finite sample", "source"),
    MetricDefinition("variance_population", "Population variance", "Mean squared deviation, ddof=0", "source_squared"),
    MetricDefinition("sd_population", "Population SD", "Square root of population variance", "source"),
    MetricDefinition("median", "Median", "Type-7 linear quantile at p=0.5", "source"),
    MetricDefinition("p05", "P5", "Type-7 linear quantile at p=0.05", "source"),
    MetricDefinition("p25", "P25", "Type-7 linear quantile at p=0.25", "source"),
    MetricDefinition("p75", "P75", "Type-7 linear quantile at p=0.75", "source"),
    MetricDefinition("p95", "P95", "Type-7 linear quantile at p=0.95", "source"),
    MetricDefinition("iqr", "Interquartile range", "P75 minus P25", "source"),
)
BASIC_METRICS = tuple(item.metric_id for item in _DEFINITIONS)
_DEFINITIONS += (MetricDefinition("area_mm2", "Area", "Region count times physical pixel-basis cross-product norm", "mm2", scopes=("native_slice", "measurement_plane", "measurement_slab")),)
SCOPED_METRICS = (*BASIC_METRICS, "area_mm2")
_DEFINITIONS += (
    MetricDefinition("axial_max_length_mm", "Axial maximum length", "Maximum in-plane Feret diameter across axial source planes", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("axial_perpendicular_width_mm", "Axial perpendicular width", "Convex-hull breadth perpendicular to the axial maximum length on the same plane", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("axial_slice_index", "Axial maximum slice", "Zero-based source-plane index containing the axial maximum length", "index_0", "integer", family="dimensions", scopes=("volume",)),
    MetricDefinition("coronal_max_length_mm", "Coronal maximum length", "Maximum in-plane Feret diameter across coronal source planes", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("coronal_perpendicular_width_mm", "Coronal perpendicular width", "Convex-hull breadth perpendicular to the coronal maximum length on the same plane", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("coronal_slice_index", "Coronal maximum slice", "Zero-based source-plane index containing the coronal maximum length", "index_0", "integer", family="dimensions", scopes=("volume",)),
    MetricDefinition("sagittal_max_length_mm", "Sagittal maximum length", "Maximum in-plane Feret diameter across sagittal source planes", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("sagittal_perpendicular_width_mm", "Sagittal perpendicular width", "Convex-hull breadth perpendicular to the sagittal maximum length on the same plane", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("sagittal_slice_index", "Sagittal maximum slice", "Zero-based source-plane index containing the sagittal maximum length", "index_0", "integer", family="dimensions", scopes=("volume",)),
    MetricDefinition("obb_long_axis_mm", "3D oriented-box long axis", "Longest extent of the physical-space PCA-oriented voxel bounding box", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("obb_intermediate_axis_mm", "3D oriented-box intermediate axis", "Intermediate extent of the physical-space PCA-oriented voxel bounding box", "mm", family="dimensions", scopes=("volume",)),
    MetricDefinition("obb_short_axis_mm", "3D oriented-box short axis", "Shortest extent of the physical-space PCA-oriented voxel bounding box", "mm", family="dimensions", scopes=("volume",)),
)
DIMENSION_METRICS = tuple(item.metric_id for item in _DEFINITIONS if item.family == "dimensions")
VOLUME_METRICS = (*BASIC_METRICS, *DIMENSION_METRICS)
_DEFINITIONS += tuple(MetricDefinition(f"p{p:02d}", f"P{p}", f"Type-7 linear quantile at p={p/100:g}", "source", family="distribution") for p in (1, 10, 90, 99)) + (
    MetricDefinition("mad", "Median absolute deviation", "Median absolute deviation from the median; unscaled, type-7", "source", family="distribution"),
    MetricDefinition("skewness", "Population skewness", "Population standardized third central moment; no bias correction; undefined for constant values", "1", family="distribution"),
    MetricDefinition("kurtosis_excess", "Population excess kurtosis", "Population standardized fourth central moment minus 3; no bias correction; undefined for constant values", "1", family="distribution"),
    MetricDefinition("histogram_entropy", "Histogram entropy", "Shannon entropy, log base 2, of finite-sample bin probabilities including underflow/overflow categories", "bit", family="distribution"),
    MetricDefinition("histogram_uniformity", "Histogram uniformity", "Sum of squared finite-sample bin probabilities including underflow/overflow categories", "1", family="distribution"),
)
DISTRIBUTION_METRICS = tuple(d.metric_id for d in _DEFINITIONS if d.family == "distribution")
HISTOGRAM_METRICS = frozenset(("histogram_entropy", "histogram_uniformity"))
QUANTILE_METRICS = frozenset(("median", "p01", "p05", "p10", "p25", "p75", "p90", "p95", "p99", "iqr", "mad"))


# Geometry is defined on the union of occupied affine voxel cells (not a mesh).
_DEFINITIONS += (
    MetricDefinition("surface_area_mm2", "Voxel-face surface area", "Sum of exposed voxel-face areas, including cavity faces; full affine cross products; no smoothing", "mm2", family="geometry", scopes=("volume",)),
    *(MetricDefinition("centroid_"+axis+"_mm", "Centroid "+axis.upper()+" (LPS)", "Volume-weighted centroid of occupied voxel cells in physical LPS coordinates", "mm", family="geometry", scopes=("volume",)) for axis in "xyz"),
    MetricDefinition("maximum_3d_diameter_mm", "Maximum 3D diameter", "Exact maximum distance between occupied voxel-cell corners, including disconnected regions; bounded search, unavailable if limit reached", "mm", family="geometry", scopes=("volume",)),
    MetricDefinition("sphericity", "Voxel-face sphericity", "pi^(1/3) * (6 V)^(2/3) / A using affine voxel volume and exposed voxel-face area; resolution dependent", "1", family="geometry", scopes=("volume",)),
    MetricDefinition("surface_volume_ratio", "Surface-to-volume ratio", "Exposed voxel-face area divided by occupied affine voxel volume", "1/mm", family="geometry", scopes=("volume",)),
)
GEOMETRY_METRICS = tuple(d.metric_id for d in _DEFINITIONS if d.family == "geometry")
_DEFINITIONS += (
    MetricDefinition("ct_range_count", "CT range samples", "Finite HU samples within the inclusive recorded range", "voxel", "integer", family="ct"),
    MetricDefinition("ct_range_fraction", "CT range fraction", "Inclusive range count divided by finite covered samples", "1", family="ct"),
    MetricDefinition("ct_range_area_mm2", "CT range area", "Inclusive HU range count times physical pixel area; requires every region sample finite", "mm2", family="ct", scopes=("native_slice","measurement_plane","oblique_plane")),
    MetricDefinition("ct_range_volume_mm3", "CT range volume", "Inclusive HU range count times original region voxel volume; requires every region sample finite", "mm3", family="ct", scopes=("volume","native_stack")),
    MetricDefinition("suvbw_mean", "SUVbw mean", "Mean finite body-weight normalized uptake in the selected region", "SUVbw", family="pet"),
    MetricDefinition("suvbw_max", "SUVbw maximum", "Maximum finite body-weight normalized uptake in the selected region", "SUVbw", family="pet"),
    MetricDefinition("suvbw_peak", "SUVbw peak (1 mL)", "Maximum 1 mL sphere mean at region lattice centres; fixed physical 1 mm midpoint quadrature, linear source sampling, full sphere support outside mask allowed; bounded research method v1", "SUVbw", family="pet", scopes=("volume",)),
    MetricDefinition("pet_mtv_ml", "FDG metabolic volume", "Region volume selected by the recorded FDG whole-region or inclusive SUV threshold rule; original region lattice", "mL", family="pet", scopes=("volume","native_stack")),
    MetricDefinition("pet_tlg", "FDG total lesion glycolysis", "Metabolic region SUVbw mean times its volume in mL", "SUVbw*mL", family="pet", scopes=("volume","native_stack")),
)
_DEFINITIONS += (
    MetricDefinition("pet_volume_ml", "PET selected uptake volume", "Volume within the segmentation meeting the recorded PET selection rule, for any tracer", "mL", family="pet", scopes=("volume","native_stack")),
    MetricDefinition("pet_uptake_volume", "PET uptake × volume", "Selected-region mean SUVbw times its volume in mL; no glycolysis interpretation for non-FDG tracers", "SUVbw*mL", family="pet", scopes=("volume","native_stack")),
    MetricDefinition("filtered_count", "Filtered samples", "Finite samples within the recorded inclusive source range", "voxel", "integer", family="filtered"),
    MetricDefinition("filtered_fraction", "Filtered fraction", "Range-selected samples divided by finite covered samples", "1", family="filtered"),
    *(MetricDefinition("filtered_"+key, "Filtered "+label, definition, "filtered_source", family="filtered") for key,label,definition in (
        ("mean","mean","Mean of finite samples in the inclusive source range"),
        ("minimum","minimum","Minimum finite sample in the inclusive source range"),
        ("maximum","maximum","Maximum finite sample in the inclusive source range"))),
    MetricDefinition("filtered_volume_mm3", "Filtered volume", "Range-selected count times original region voxel volume; all region samples must be finite", "mm3", family="filtered", scopes=("volume","native_stack")),
    MetricDefinition("filtered_area_mm2", "Filtered area", "Range-selected count times physical plane pixel area; all region samples must be finite", "mm2", family="filtered", scopes=("native_slice","measurement_plane","oblique_plane")),
)
FILTERED_METRICS = tuple(d.metric_id for d in _DEFINITIONS if d.family == "filtered")
STANDARD_PET_METRICS = ('suvbw_mean','suvbw_max','suvbw_peak','pet_volume_ml','pet_uptake_volume')
CT_METRICS = tuple(d.metric_id for d in _DEFINITIONS if d.family == "ct")
PET_METRICS = tuple(d.metric_id for d in _DEFINITIONS if d.family == "pet")
CLINICAL_METRICS = (*CT_METRICS, *PET_METRICS, *FILTERED_METRICS)

DEFAULT_METRICS = (*SCOPED_METRICS, *DISTRIBUTION_METRICS)

# A distinct scope prevents comparison metrics entering quantitative presets.
_DEFINITIONS += tuple(MetricDefinition(key, label, definition, unit,
    'integer' if key.endswith('_count') else 'number', family='segmentation_comparison',
    scopes=('segmentation_comparison',), reference_fixture_ids=('STAT-COMP-B',))
    for key, label, definition, unit in (
        ('dice', 'Dice', '2 TP / (2 TP + FP + FN); both empty = 1', '1'),
        ('iou', 'Intersection over union', 'TP / (TP + FP + FN); both empty = 1', '1'),
        ('precision', 'Precision', 'TP / (TP + FP); empty denominator unavailable', '1'),
        ('recall', 'Recall', 'TP / (TP + FN); empty denominator unavailable', '1'),
        ('tp_count', 'True positives', 'Matched selected labels on the recorded comparison lattice', 'voxel'),
        ('fp_count', 'False positives', 'Comparison-only selected positions on the recorded lattice', 'voxel'),
        ('fn_count', 'False negatives', 'Reference-only selected positions on the recorded lattice', 'voxel'),
        ('hd100_mm', 'Hausdorff distance (HD100)',
         'Native exposed voxel-face centres in shared physical space; maximum of both directed exact nearest-centre distances', 'mm'),
        ('hd95_mm', 'HD95 (pooled surface points)',
         'Native exposed voxel-face centres; pool both directed exact nearest-centre distance samples with equal sample weights; Hyndman-Fan type-7 linear 95th percentile', 'mm'),
        ('surface_dice', 'Surface Dice (voxel faces)',
         'Sum of physical exposed-face areas whose centre has nearest opposite centre distance <= recorded tolerance_mm, divided by total exposed-face area of both masks; full-affine areas; cavities included', '1'),
    ))


def validate_metric_selection(values):
    if (type(values) is not tuple or not values or len(values) > len(_DEFINITIONS)
            or any(type(v) is not str for v in values) or len(set(values)) != len(values)):
        raise ValueError("Select at least one distinct statistics measurement")
    for value in values:
        resolve(value)
    return values


def definitions() -> tuple[MetricDefinition, ...]:
    return _DEFINITIONS


def resolve(metric_id: str, method_version: str = "1") -> MetricDefinition:
    for item in _DEFINITIONS:
        if (metric_id, method_version) == (item.metric_id, item.method_version):
            return item
    raise ValueError("Unsupported statistics metric or method version")
