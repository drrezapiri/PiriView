# 116.1   Count physical surface samples

Inspect Block in A. An overlap score counts foreground positions. Boundary measurements instead use the exposed faces of each mask on its own native grid. A face touching another foreground voxel of the same target is internal. Faces adjoining background, cavities or the outside of the array are exposed.

## Reconstruct the sampling

1. Place one point at the centre of every exposed face. Use physical coordinates. Transform the comparison face centres into the validated common frame.
2. For every reference point find the nearest comparison centre by Euclidean distance in millimetres. Repeat in reverse. This allows different numbers of points on the two sides.
3. Keep the area of each originating face. On this grid axial faces contribute 1 mm² each and the other faces 2 mm² each.

Each A box contributes 2 × (10 × 8 + 10 × 4 + 8 × 4) = 304 face centres, but 448 mm². The two masks contribute 608 distances over 896 mm².

> Point counts and surface area have different weights on anisotropic grids. The distance percentiles give each sampled centre equal weight. Surface Dice weights that centre by its face area.

[Interpret empty labels and missing results](blockempty.md) · [Read HD100 and HD95 and check ASD availability](blockhd.md)
