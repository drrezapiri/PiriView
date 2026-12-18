# 50.3   Reconcile four kinds of evidence

The checks below use the original reference coordinates, with exact paths supplied to the application. The line endpoints were placed through Qt at the intended edges. The recorded values include the effect of rounding to widget pixels.

| Method | Focal at 24 / 48 mm | Oblique at 40 mm |
| --- | --- | --- |
| Ideal circular area | 78.54 / 28.27 mm² | 78.54 mm² |
| Native axial mask count × 0.25 | 79.25 / 28.25 mm² | 97.25 mm², tilted cut |
| Orthogonal image count × 0.25 | 79.25 / 28.25 mm² | 77.25 mm² |
| PiriView profile area | 79.25 / 28.25 mm² | 77.6042 mm² |
| Profile equivalent diameter | 10.0451 / 5.9974 mm | 9.9403 mm |
| PiriView Diameter line | 10.02 / 6.01 mm | 10.02 mm |

To reproduce the native row, count nonzero centres on FocalMask file slices 56 and 104. There are 317 and 113. ObliqueMask has 389 on slice 104. For the reconstructed row, separately count samples ≥170 in the 37 × 37, 18 mm section returned by the reconstructor. Oblique has 309. These counts are independent arithmetic on different grids.

The model uses a linear edge ramp to imitate partial volume. Trilinear resampling can move the midpoint crossing. The profile sums intersected parts of labelled voxel cells and can retain fractional contributions. It is independent of the displayed pixels. The tooltip rounds to two decimals.

A shifted path, different tangent, smoothing, threshold or endpoints can change the comparison. Record those conditions before comparing results. Agreement in one straight example cannot validate a general method.

[Inspect the graph](diamgraph.md) · [Cylinder geometry](tiltedtube.md)
