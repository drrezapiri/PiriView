# 97.2   Save and inspect CSV tables

**Batch exercise 25 · Exchange tabular results.** Select the saved whole-volume job. Use a new destination. Keep the supplied original archive intact.

1. In **Export** set **Format → CSV tables in ZIP (.zip)**. Choose **One combined file**, keep the same tables and metrics and select **Export run…**.

2. Extract a copy. Inspect cases.csv and results_long.csv as UTF-8. Compare a Case ID, Run ID, measurement, value, unit and reason with the workbook.

3. Select the saved comparison. Choose **Export run…**, select the CSV package filter and open results.csv in the resulting ZIP. Check label mapping.csv and cohort summary.csv as well.

![Figure 329. External view in LibreOffice Calc of the corresponding Comparison.xlsx Results sheet. The orange outline marks Value. Check Unit and Status beside it.](../assets/manual/c-329.png)

**Check.** The comparison has 120 measurement rows. In Case_001 tp_count is 800. If you see one long column, import with comma separation, double-quote handling and a decimal point. Preserve IDs as strings.

[Read text safely](study9707.md) · [Comparison tables](study9705.md)
