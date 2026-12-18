# 87.2   Measure an inclusive stack

**Batch exercise 14 · Obtain combined and per-slice results.** Use the same twelve cases. Keep only **Region positions** and **Mean**. Set Recorded histogram bins to 8 for the compact example.

1. Choose **Slice range + per-slice table**. Select Axial. Set **First slice (1-based)** to 5 and **Last slice (inclusive)** to 7.

2. Run and select the new job. On **Export** include **Results** and **Per-slice**. Compare your tables with Batch/Examples/Range.xlsx.

3. Check Case_001. The stack covers displayed slices 5, 6 and 7, corresponding to array indices 4, 5 and 6. Find the separate scope rows before summing anything.

![Figure 299. The last index belongs to the stack. Each case must support the requested range.](../assets/manual/c-299.png)

**Check.** Three slices contain 100 positions each. Means are 73.5, 83.5 and 93.5. Combined mean is 83.5. The stack has 300 voxels, or 600 mm³ independently. The whole structure contains 2,000 mm³. Do not count the stack again when adding slice contributions.

If the final field is hidden, verify Scope. Set the last value at least as high as the first before opening options.

[Unequal areas](study8703.md) · [Range errors](study8704.md)
