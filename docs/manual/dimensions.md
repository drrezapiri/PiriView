# 25.4   Measure the longest extent

Choose **Whole volume** on Ramp and include the geometry metrics under **More**. These measurements use the physical corners of complete occupied cells. They include all pieces of the label. An isolated island can dominate a result. Empty labels have no measurable extent.

## Plane by plane

For each native section form the convex hull of occupied pixel corners. Its farthest pair gives the maximum length. Take the section with greatest length and measure the span of all hull projections perpendicular to that line. This width is a bounding breadth. The maximum slice is the first winning **zero-based** source index.

| Displayed names | Ramp calculation | Result |
|---|---|---|
| Axial maximum length, Axial perpendicular width, Axial maximum slice | 10 × 8 mm rectangle | 12.8062 mm, 12.4939 mm, 14 |
| Coronal maximum length, Coronal perpendicular width, Coronal maximum slice | 10 × 10 mm rectangle | 14.1421 mm, 14.1421 mm, 10 |
| Sagittal maximum length, Sagittal perpendicular width, Sagittal maximum slice | 8 × 10 mm rectangle | 12.8062 mm, 12.4939 mm, 8 |

For sides a and b the diagonal L = √(a² + b²). Perpendicular width is 2ab / L. Index 14 corresponds to axial image 15.

## Through the volume

**Maximum 3D diameter** is the greatest distance between any two occupied voxel-cell corners. Ramp gives √(100 + 64 + 100) = **16.2481 mm**. The bounded exact search can report a resource limit.

**3D oriented-box long axis**, **3D oriented-box intermediate axis** and **3D oriented-box short axis** are the sorted extents along principal axes of the occupied physical volume. Include the cells’ own covariance, project their corners and take maximum minus minimum along each axis. Ramp gives **10, 10 and 8 mm**. Near-equal axes may be sensitive to small edits.

[Surfaces and centres](surfacearea.md) · [Repeat the calculation](runstats.md)
