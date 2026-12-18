# 24.7   Choose a batch analysis

Batch Statistics uses saved case checkpoints. Save current work before selecting cases in **Batch Workspace**. Confirm that the intended images, masks and reviewed relationships are present in each checkpoint.

## Quantitative statistics

1. Choose **Analysis type → Quantitative statistics**. Check ordered source channel roles and the saved case tree. Select the intended segmentations and labels. Do not rely on equal list positions across cases.
2. Choose a **Statistics preset** or source defaults. Select **Whole volume**, **Specified native slice** or **Slice range + per-slice table**. For slice scopes select Axial, Coronal or Sagittal and one-based inclusive limits. Index 17 belongs to each case’s own grid.
3. Review **Metrics and CT/PET options…**. Use **Use palette settings** or **Use saved run settings** when applicable. Save or open a calculation preset for repeat use. Check missing channel roles and calibration before choosing **Run selected cases**. Use **Resume / retry** for eligible incomplete work.

## Segmentation comparison

Select **Segmentation comparison**. Set reference and comparison maps per case. Use **Map labels…** to review pairs and grouping. Set **Surface Dice tolerance for this run** (0–1,000 mm, up to three decimals) and any pair overrides. Review **Reported metrics**, optional pooled overlap and [the denominators](agreement.md) before running.

## Export a saved run

For a [saved comparison](blockmatchout.md), choose **Export run…** and select the file format. For a [quantitative job](blockexport.md), on **Export** select Excel or CSV tables in ZIP, combined output or separate files in a new folder. Review recorded names, all or selected calculated metrics, tables and optional columns. Choose **Export run…**. An omitted calculation cannot be recovered by ticking an export field. Rerun if needed. Retain the case status, units, missing reasons and provenance.

[Batch study](blockstudy.md) · [Calculation](batchcalc.md) · [Pair mapping](blockpair.md) · [Surface metrics](surfacescore.md) · [Inspect scalar results](resultswindow.md) · [Complete Batch workflow](study8501.md) · [Practice cases](study7503.md)
