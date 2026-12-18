# 140.3   Read the Results table

![Figure 453. Results before training. Dashes and unavailable models do not represent measured zeros.](../assets/manual/a-resulttable.png)

Select a **Fold / Partition**. Read **Status**, **Foreground Dice**, **Foreground IoU** and **Model**. Open **Details** for per-class information, validation membership, logs, artifacts and checkpoint history. **View fold log** returns to Run. **Configure postprocessing…** leads to the saved recipe in Models.

The reader uses the owned attempt’s validation/summary.json and checks membership. Nonfinite or missing values remain unavailable. For each comparable metric, only available completed-fold values contribute. Check the count alongside the mean. Every contributing fold receives equal weight.

**Educational arithmetic.** Two fold means of 0.60 and 0.90 give a mean of 0.75. Population SD is the square root of ((−0.15)² + 0.15²) / 2, or 0.15. If those folds held 2 and 8 cases, the corresponding case-weighted mean of those two summaries would be 0.84. Neither operation pools confusion counts.

Report partial standard cross-validation as partial. Repeated custom validation may count a subject several times. An average across training folds does not measure a deployed ensemble on an independent test cohort.

[Distinguish a plateau from a failed fit](aiinterpret.md) · [Choose the exact fold set](aideploy.md)
