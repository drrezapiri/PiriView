# 5.2   Check a result in millimetres

The two bright points have known coordinates. You can check the answer independently using the grid in `Reference.json`. Indices below start at zero. The viewer numbers images from one.

| Landmark | Column, row, slice | LPS position in mm |
| --- | --- | --- |
| A · screen left | 90, 63, 32 | −30, −37, 0 |
| B · screen right | 150, 63, 32 | 30, −37, 0 |

## Calculate the reference

The separation is 150 − 90 = **60 columns**. Each column spans **1 mm**. Both centres have the same row and slice, so there is no vertical or through-plane contribution. The distance is **60 × 1 mm = 60 mm**. Equivalently, the first physical coordinate changes from −30 mm to +30 mm.

For points in an orthogonal grid, multiply each index difference by that axis's spacing, square the three physical differences, add them and take the square root. For general volumes, use the physical coordinates of the points. Counting display pixels ignores zoom and spacing.

## Compare with Figure 14

| Quantity | Value |
| --- | --- |
| Independent physical separation | 60.00 mm |
| Captured ruler before display rounding | 59.95894 mm approximately |
| Displayed length | 59.96 mm |
| Displayed result minus reference | −0.04 mm |

The mouse lands on screen positions that can correspond to fractional image coordinates. The two-decimal display rounds the resulting length. Rounding alone does not explain the whole difference. A different zoom or pointer placement can produce a slightly different result.

> **Check**   If your result is far from 60 mm, check spacing, the active image and the exact centres. Repeat at higher magnification. This example demonstrates a geometry check. It sets no clinical tolerance.

[Repeat the ruler exercise](measure.md) · [Review the data](../reference/case.md)
