# 25.1   Count positions, samples and volume

In [Exercise 14](runstats.md) the label defines a region. The chosen source determines which of its positions supply usable values. Counts use voxels for volumes and pixels for planes.

| Displayed measure | Definition | Ramp volume |
|---|---|---|
| Region positions | R, all selected positions | 400 |
| Covered samples | S, positions with source support | 400 |
| Uncovered positions | O = R − S | 0 |
| Finite samples | F, covered and finite | 400 |
| Excluded samples | E = S − F, NaN or infinity | 0 |
| Volume | R × absolute determinant of the three affine step vectors | 800 mm³ |
| Area | Plane count × magnitude of the cross product of its two step vectors | 80 mm² on image 17 |

For 100 positions with 8 outside support and 2 invalid within coverage, S = 92 and F = 90. Geometry still uses 100. If there is no numerical source, sample counts can be unavailable. A valid empty mask has zero occupied volume. A missing measurement is never evidence of zero.

For orthogonal voxels multiply all three spacings. Divide mm³ by 1,000 for mL and mm² by 100 for cm². With shear use the full affine. A partially intersected boundary voxel contributes a discrete position when included.

## Why a sphere is different

A mathematical sphere of radius 10 mm occupies 4π × 10³ / 3 = 4,188.79 mm³. In Field, 2,047 voxel centres satisfy the radius test. Their cells occupy **4,094 mm³**, about 2.26% less. The central section contains 317 mm². Sampling and grid placement explain this difference.

[Run the sphere example](seedvolume.md) · [Check intensity measures](moments.md)
