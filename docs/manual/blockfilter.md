# 112.1   Add a filtered result without changing the mask

Use the original **image** channel and Ref Block. On **CT/PET and histograms** tick **Source range · image**. Choose **Original source units**, minimum 100 and maximum 120. Both limits are inclusive. Check the **Optional source range** measurements and confirm. Use Whole volume.

![Figure 376. Only samples from 100 through 120 qualify. The saved segmentation is unchanged.](../assets/manual/b-ranges.png)

| Result | A | B and C |
|---|---|---|
| Filtered count | 162 | 0 |
| Fraction | 162 / 320 = 0.50625 | 0 |
| Filtered volume | 324 mm³ | 0 mm³ |
| Filtered mean | 17,873 / 162 ≈ 110.32716 | No samples in range |

Confirm that the ordinary A mean remains 116.5. Filtered Area belongs to a plane. Inspect the reason when a physical result lacks complete finite support. For calibrated PET the filter can use SUVbw if available. See [source filtering](rangefilter.md).

> Each of the first two checked roles can have its own range. Recheck both role names after changing the selection or order.

[Record the histogram once per run](blockbins.md) · [Use an inclusive HU range on an eligible source](blockct.md)
