# 31.2   Trace a colour to its source

**Start with geometry.** The segmentation supplies a physical surface. A reviewed reference image can supply scalar values even if it is a generic NIfTI. Additional associated image choices require suitable CT geometry and a reviewed mapping. A compatible reviewed fusion can supply its overlay through its base. This does not register unrelated series automatically.

**Follow one vertex.** After smoothing and reduction, each mesh vertex has a position in the scene. The inverse scalar-image transform converts this position to fractional source indices. Trilinear interpolation weights up to eight neighbouring voxel centres by distance along the three axes.

For Gradient, position 35.25 along X gives 0.75 × 35 + 0.25 × 36 = **35.25**, regardless of Y and Z. On an unsmoothed boundary the surface can lie half a sample beyond the last selected centre. It can therefore use a neighbouring intensity outside the label. This is neither a regional mean nor a maximum along a surface normal.

| Where the point lands | What to expect |
|---|---|
| Outer half voxel | Within the source footprint the coordinate clamps to the edge centre. |
| Outside the footprint | No scalar support. The surface uses grey. |
| Missing neighbour | A NaN with positive weight can invalidate the interpolation. A zero-weight neighbour does not contribute. |
| Beyond the chosen colour span | Finite samples take the limiting colours. Their source values remain intact. |

A shifted association can produce a plausible but displaced pattern. Check landmarks on [reviewed slices](fusion.md). Use [Statistics](statinputs.md) for a numerical answer. Changing the mesh can move sampled points even when the mask count is identical.

[Sample the interior](voxelheat.md) · [Compare ranges](colourspan.md)
