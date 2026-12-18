# 25.5   Interpret the surface and centre

Use the whole Ramp label on Field. Its 10 columns, 8 rows and 5 sections occupy a physical cuboid 10 × 8 × 10 mm. Volume V = 800 mm³. These shape measures depend on grid geometry and label occupancy. They do not use source intensity as weight.

| Displayed measure | Definition | Ramp |
|---|---|---|
| Voxel-face surface area | A, sum of exposed face areas. Use cross products of the two defining step vectors. | 2 × (80 + 100 + 80) = 520 mm² |
| Surface-to-volume ratio | A / V, surface per unit volume | 0.65 per mm |
| Voxel-face sphericity | Surface area of an equal-volume sphere divided by A, or cube root of (36πV²) divided by A | 0.80145, dimensionless |
| Centroid X (LPS), Centroid Y (LPS), Centroid Z (LPS) | Volume-weighted mean of physical cell centres in each coordinate | −51.5, −34.5 and 0 mm |

## Check the coordinates

Zero-based x runs from 8 to 17, y from 10 to 17 and z from 14 to 18. The mean index is (12.5, 13.5, 16). Add the physical steps to the LPS origin (−64, −48, −32). Positive axes point left, posterior and superior. A centroid may fall in a cavity or between disconnected elements.

Exposed interior cavity faces count too. These values can change markedly after filling, smoothing or changing resolution. A triangulated, smoothed 3D display can show a different surface. Ratios require nonzero denominators. A centre requires occupied cells. Check unavailable reasons for empty or unsupported inputs.

[Check dimensions](dimensions.md) · [Compare two boundaries](surfacescore.md)
