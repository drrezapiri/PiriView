# 89.2   Understand which grid counts

For overlap PiriView samples the **Reference** grid. The saved primary images and their verified spatial relationship matter. Comparison does not estimate registration.

| Recorded policy | Interpretation |
|---|---|
| native_exact | Identical grid with identity transform. Integer labels are compared position by position. |
| nearest_cell_v1 | A valid physical mapping exists. Each reference centre is mapped back into the comparison grid and sampled by nearest cell. |
| unavailable | No usable validated relationship. Inspect the reason, including spatial_relationship_not_validated. |

For a mapped position with continuous comparison coordinate u on an axis of length n, support starts at −0.5 inclusive and ends at n − 0.5 exclusive. Choose floor(u + 0.5). Positions outside the comparison grid are background. Predicted tissue outside the reference field is never visited by the overlap count.

Different dimensions, spacing, orientations or origins therefore require review of physical coverage. A valid transform can support unequal grids. Equal dimensions alone establish nothing. Inspect structures at both ends and compare physical landmarks. Reversing unequal grids can change overlap.

Surface metrics instead compare native face centres in a common physical frame. A missing transform, resource limit or absence of a surface may leave results unavailable.

[Inspect geometry](study8104.md) · [Face distances](study9201.md)
