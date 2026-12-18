# 22.2   Check what the crop preserves

Continue with [the masked Sphere](masklab.md). Select image 6 of 11. Toggle the copied Sphere label off to inspect the image itself. The centre retains 100. Outside the sphere the floating-point data contain **NaN**, an invalid sample. A genuine zero inside a valid mask remains zero.

![Figure 95. The new series fits the available window. Its apparent enlargement reflects the smaller field of view.](../assets/manual/cropview.png)

## Compare the same physical box

The crop encloses the selected region. Spacing and direction remain unchanged. The origin shifts to the first retained grid position. In Field the zero-based start is (32, 12, 11) in x, y, z. In LPS millimetres this becomes (−32, −36, −10). The centre maps back to (−22, −26, 0) in both images.

| Independently counted in the 21 × 21 × 11 box | Finite positions | Finite mean |
|---|---|---|
| Original box including background | 4,851 | −246.8151 |
| Masked box with 2,804 exclusions | 2,047 | 100 |
| Sphere label on either image | 2,047 | 100 |

The first two rows are array checks. To verify the last, run [Statistics](runstats.md) separately on each Sphere label. Both should give 4,094 mm³. If crop is off, the original grid remains with excluded positions outside the mask. A ruler still measures physical distance. An intensity ROI crossing the mask must account for exclusions.

[Masked fusion and output](bundle.md)
