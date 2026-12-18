# 152.4   Calculate the chosen plane by hand

**target_label** must identify exactly one named nonzero value in the locator’s declared labels and have occupied voxels. Names are matched exactly. An absent, duplicate or empty target stops selection. Check that the source and prediction cover the same original full grid.

Let n(k) count target voxels in zero-based axial array section k. Suppose sections 4, 5 and 8 contain 8, 1 and 1 voxels respectively. This is an arithmetic example.

| Rule | Calculation |
|---|---|
| voxel_centroid_nearest_even | Sum k × n(k) over all sections and divide by the total count. (32 + 5 + 8) / 10 = 4.5. The nearest even integer at the tie is 4. |
| extent_midpoint_nearest_even | Average the first and last occupied indices. (4 + 8) / 2 = 6. Interior gaps carry no weight. |

Section 6 in this example is empty. Even the centroid can lie in a gap. Review the selected anatomy. A **manual_slice_override** is null or an in-range zero-based integer in a compatible definition. It applies after presence checks. It is not the one-based component dialog control.

The plane origin equals the source origin plus k times the third spatial affine column. With a 2 mm positive slice step along z and index 4, the z displacement is 8 mm. Preserve the full signed vector for oblique grids.

[Wire the locator to a second model](aiedges.md) · [Change parameters in a child revision](aieditor.md)
