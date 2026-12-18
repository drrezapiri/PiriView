# 120.1   Trace a cohort score back to a pair

Select the saved **1 mm comparison** in history. Choose **Export run…** and select **CSV package** or **Excel workbook** in the save dialog. Comparison uses the recorded configuration directly. The quantitative Export layout does not apply.

## Reproduce the Block result in CSV

1. Open **cases.csv**. Match the three Case IDs to successful rows. In **label mapping.csv** confirm C uses Block 1 → Focus 7, group Block. Check mapping origin, override and effective tolerance.
2. In **results.csv** find its reference and comparison segmentation IDs, pair status, metric, value, units and method. C should have Dice 2/3 and Surface Dice 0.75.
3. In **cohort summary.csv** filter to Block and dice. Check macro 0.822222 and pooled 0.8125. Compare eligible counts and reasons with **aggregation dictionary.csv** and **frozen configuration.csv**.
4. Retain **cohort.json**, **analyses.json**, **manifest.json**, provenance and dictionary with the tables. The saved cohort identifies the exact historical calculation.

For a historical pair-only job expect less information. Do not silently substitute a newer summary for the original comparison.

[Verify a slice export and resolve size errors](blockexportcheck.md) · [Export native images and masks by case](blocknative.md)
