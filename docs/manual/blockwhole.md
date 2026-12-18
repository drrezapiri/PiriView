# 110.1   Verify the whole-volume results

Find **results_long.csv** in the combined CSV ZIP. Filter to Whole volume and Block. Read Status before Value. Compare the unrounded numbers with **Blocks/Checks.json**.

| Case | Positions | Volume, mm³ | Mean | Population SD |
|---|---|---|---|---|
| A | 320 | 640 | 116.5 | 12.419742 |
| B | 40 | 80 | 200 | 5.656854 |
| C | 32 | 64 | 299.5 | 5.590170 |

## Work through A

In zero-based file coordinates the reference spans x = 18…27, y = 16…23, z = 4…7. It contains 10 × 8 × 4 = 320 positions. Each voxel occupies 1 × 1 × 2 = 2 mm³. Divide 640 by 1,000 for 0.640 mL.

The signal is x + 2y + 10z. Its mean is 22.5 + 2 × 19.5 + 10 × 5.5 = 116.5. The minimum is 90 and maximum 143. The [population variance](moments.md) is 154.25, so the SD is its square root.

> A result of 18 positions and 36 mm³ points to Marker. A mean of 118.5 with the right volume points to TestA, shifted two columns.

[Check the plan and run it](blockplan.md) · [Measure a single native plane](blockslice.md)
