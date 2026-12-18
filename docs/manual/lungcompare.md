# 68.3   Compare original and processed maps

**Lung exercise 19 · Test a change in membership.** Use Study Signal after [exercise 16](applylung.md). Keep the original and the three-step result. Work on the same masked overlay in both runs.

1. Select the original defect in Statistics, Whole volume. Run the metrics from [exercise 14](lungstats.md). Record the region and source. Repeat with the defect under POST PROCESS 1.
2. Check the second run’s Details and inspect both histograms. Compare the mean and volume separately.

![Figure 246. Processed defect on the same map. Read the region count before rounding the mean.](../assets/manual/l-processed.png)

| Quantity | Original | Processed |
|---|---|---|
| Defect / normal voxels | 3,565 / 76,507 | 3,924 / 76,148 |
| Defect / normal mL | 7.130 / 153.014 | 7.848 / 152.296 |
| Mean / population SD | 15.4509 / 3.5609 | 16.8313 / 6.2618 |
| Quick | 4.5% | 4.9% |

3. Select cells and press **Ctrl+C** or choose **Copy all**. Use **Export current…** for a single run and **Export all…** for the collection. Inspect **Excel workbook** or the **CSV package** with the correct identifiers.

If both rows show 3,565, recheck which segmentation is ticked and rerun. Do not copy a historical row as a new calculation.

[Export controls](resultswindow.md) · [Full sequence changes](orderdelta.md)
