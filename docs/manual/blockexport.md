# 119.1   Build a combined workbook or CSV package

Select the completed quantitative Whole volume job in the lower pane. Choose **Export** in the upper pane. Verify its saved metric choices before deciding which tables to include.

![Figure 401. A combined workbook with all recorded measures and display names selected.](../assets/manual/b-export.png)

1. For the tutorial choose **CSV tables in ZIP (.zip)** and **One combined file**. Keep Summary, Results, Per-slice and Histograms checked. Empty optional tables can be omitted.
2. Keep names for this invented exercise and select **All metrics calculated in the saved run**. Choose **Export run…**. Save to a fresh filename such as **BlockWhole.zip**. Confirm replacement only if the previous export is expendable.
3. Inspect the Cases rows and match the [expected values](blockwhole.md). Repeat with **Excel workbook (.xlsx)** if you prefer worksheets. Verify the table names and one recorded result.

Selection changes in the upper Calculation pane never recalculate the selected stored job during export. To obtain an omitted measurement return to Calculation and explicitly start a new job.

[Reopen the intended comparison snapshot](blockhistory.md) · [Export separate files with fewer columns](blockprofile.md)
