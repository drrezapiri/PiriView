# Length, area, volume and shape

For physical points p and q in millimetres on a common plane, the ruler distance is the Euclidean length of q − p. Square the coordinate differences, add and take the square root. In the [ring example](../manual/distance.md) the two centres are 60 mm apart. A projected view can conceal separation in depth.

**Occupied cells.** Let a, b and c be the physical step vectors. With N selected cells in a native volume, V = N × |a · (b × c)| in mm³. For a plane with steps u and v, occupied area is N × |u × v| in mm². The vertical bars mean absolute value for a scalar and length for a vector. Divide mm³ by 1,000 for mL.

The [Ramp example](../manual/counts.md) has 400 cells at 2 mm³ each, giving 800 mm³. Its selected section contains 80 pixels covering 80 mm². A [drawn ROI](../manual/shapes.md) and a count of included pixel centres can describe different areas. Check which quantity is displayed.

**Surface.** Sum exposed face areas A, including internal cavity faces. For the [10 × 8 × 10 mm block](../manual/surfacearea.md), A = 520 mm² and A/V = 0.65 per mm. Sphericity is the cube root of 36πV² divided by A. The centroid averages cell centres weighted by physical volume. These are voxel measurements. Changing display mesh smoothing cannot refine them.

If the grid, scope or region is unsuitable, inspect metric availability. Do not substitute screen pixels or a rendered silhouette for physical dimensions.
