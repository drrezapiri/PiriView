# Statistics and comparison methods

Use Statistics to select sources, regions, labels and measurements. Check the source, units, sampling scope and exclusions before exporting CSV or XLSX. A missing metric carries a reason. Do not treat it as a numerical zero.

## Core calculations, method version 1

Arrays use (z,y,x). affine columns use (x,y,z), LPS millimetres. Require finite
invertible affine and regular geometry. Native equality requires reviewed coordinate
anchors, equal shapes and maximum voxel-centre corner/step discrepancy <=1e-4 mm.
Otherwise return grid_mismatch. Shape similarity never establishes registration.
Full-affine count volume/plane area can support shear. Resampling/shape methods
must declare their own support.

Use original source samples before W/L, LUT, RGB, opacity or VTK. No implicit
clipping, weighting, normalization or calibration. Geometry includes all selected
positions, even nonfinite intensities. Use float64 stable two-pass or mergeable
central moments, not E[x²]-E[x]². Overflow returns error/numeric_overflow.

Let R=region positions, S=positions with covered source support, F=finite samples,
E=S-F and O=R-S. Require R=S+O, S=F+E. Missing source makes sampling counts
null/no_source, not measured zeros. A valid empty region has zero counts/geometry
and null/empty_region intensity metrics. Nonempty F=0 gives no_finite_samples.
Unknown scalar units allow basic summaries as source_value, but not HU/SUV packs.

| Metric ID | Definition | Unit |
| --- | --- | --- |
| region_count | R | voxel (volume) or pixel (plane) |
| sample_count, finite_count, excluded_count, out_of_coverage_count | S, F, E, O | Matching sample unit |
| volume_mm3 | R × abs(det(affine spatial 3×3)). volume only | mm3. Explicit mL presentation /1000 |
| area_mm2 | R × norm(cross(row_step,column_step)). plane/slab only | mm2. Explicit cm² presentation /100 |
| mean, minimum, maximum | Finite mean, min, max | Source unit |
| variance_population, sd_population | sum((x-mean)²)/F, square root. Ddof=0. F=1 yields 0 | Squared source unit / source unit |
| median, p05, p25, p75, p95 | Exact unweighted type-7 linear quantile | Source unit |
| iqr | p75-p25 | Source unit |

For sorted x, h=(F-1)p, interpolate x[floor(h)] and x[min(floor(h)+1,F-1)]
with weight h-floor(h). F=1 returns its value. This fixes
[NumPy method="linear"](https://numpy.org/doc/stable/reference/generated/numpy.percentile.html).
Above the exact-quantile work limit return resource_limit, not approximate values.
Whole-volume summaries use original samples, never averages of slice means/quantiles.
Overlapping owners remain separate. Union requires an explicit region.

## Comparing segmentations

Review the reference and candidate, choose label pairs and specify the Surface Dice tolerance in millimetres. Zero asks for exact agreement of surface points. Choose a tolerance suitable for the application. Review each pair and coverage before interpreting cohort summaries.

**Spatial authorization.** Saved segmentation coordinate anchors and
`SegmentationService.mapping` / `ImagingService.image_coordinate_mapping` own the
relationship: same saved anchor, validated shared frame, or existing exact-pair
user coordinate link/rigid alignment. GEOM's saved evidence readiness check rejects
unreviewed, retained-original, incompatible and independent geometry. No fresh
geometry assessment, transform estimation, transitive registration or shape/affine
similarity establishes approval. Missing approval retains every requested metric
as null with `spatial_relationship_not_validated`, without blocking another case.
