# 86.3   Measure the complete cohort

**Batch exercise 12 · Run a whole-volume job.** Start with the twelve Signal cases and [Signal.json](study8601.md), or make the same five selections manually.

1. In **Calculation** choose **Quantitative statistics**, role image and Reference → Core per case. Check 12/12 resolved. Select **Whole volume**.

2. Open **Metrics and CT/PET options… → Metrics**. Confirm explicit settings. Use **Select group** or **Clear group**, individual checks, **Select all** or **Restore defaults** deliberately. Review the list again after changing defaults.

3. Accept and choose **Run selected cases**. Wait for 12 completed cases. Export the recorded job as in [exercise 24](study9701.md).

![Figure 297. Five checked measures. Clear the automatic option before editing the list.](../assets/manual/c-297.png)

**Check.** Case_001 gives 1,000 voxels, 2,000 mm³, mean 118.5, minimum 60 and maximum 177. Cases 006 and 008 have zero Core volume and unavailable intensity summaries. If 001 reads 900 voxels inspect the chosen map. Correct it and start another job.

[Metric availability](study8604.md) · [Individual slice](study8701.md)
