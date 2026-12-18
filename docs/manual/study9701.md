# 97.1   Save one Excel workbook

**Batch exercise 24 · Produce a combined workbook.** Open the completed 12-case whole-volume job. Confirm **Analysis type → Quantitative statistics** and the saved run summary.

1. Choose **Export**. Set **Format → Excel workbook (.xlsx)** and **Organisation → One combined file**.

2. Check Summary, Results, Per-slice and Histograms. Keep the optional columns and recorded names only for these synthetic files. Leave **All metrics calculated in the saved run** checked.

3. Choose **Export run…**. Enter a new file name in a writable location. Confirm replacement only if the previous output is expendable.

![Figure 328. The table, identity and measurement choices apply to the selected saved quantitative run.](../assets/manual/c-328.png)

**Check.** Compare with Batch/Examples/Quantitative.xlsx. Eight worksheets, 12 Cases rows and 60 Results rows. No Per-slice sheet was created for the whole-volume job. If a sheet is missing, verify both the export selection and the original calculation.

A comparison instead uses **Export run…** and the file-type picker directly. Its reported metrics come from the retained plan.

[Separate files](study9703.md) · [Workbook structure](study9704.md)
