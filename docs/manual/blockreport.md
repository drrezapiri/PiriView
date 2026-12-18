# 114.6   Select the outputs and start the comparison

Scroll down in **Calculation**. Verify **3/3 cases mapped**. Review the entire **Reported metrics** list using its own scroll bar.

![Figure 387. The run retains case-average summaries. Pooled overlap is optional.](../assets/manual/b-comparisonoptions.png)

| Identifiers | Interpretation |
|---|---|
| dice, iou | Common foreground relative to both masks or to their union. |
| precision, recall | Correct fraction of the comparison and recovered fraction of the reference. |
| tp_count, fp_count, fn_count | Overlap, excess and missed voxels on the reference grid. |
| hd100_mm, hd95_mm | Maximum and pooled 95th percentile boundary distance. |
| surface_dice | Fraction of surface area matched at the effective tolerance. |

Select all ten for the exercise. Tick **Also calculate pooled / micro overlap**. Choose **Run selected cases**. Use **Cases**, **Per-case comparison** and **Cohort summary** in that order. Keep the report selection with the results. A suppressed value in the displayed report can still have underlying data used by another calculation.

[Choose a surface tolerance in millimetres](blocktolerance.md) · [Understand which voxels are compared](blocklattice.md)
