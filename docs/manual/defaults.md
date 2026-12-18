# 24.3   Pick metrics and save settings

Open **Settings → Preferences → Statistics**. Set **Result decimal places** from 0 to 10 (initially 2). Choose metrics for future calculations, use **Select all** or **Restore defaults**, and confirm. Basic and Distribution are initially enabled. Geometry can take substantially longer.

![Figure 102. Preferences govern future selections and presentation. A saved result retains its recorded metrics.](../assets/manual/statprefs.png)

## Save a repeatable selection

1. In the Statistics palette expand **Metrics → More**. Check the actual source component and scope. Geometry requires an eligible volume. Calibration and scope also determine which metrics can be selected.
2. Open **Details / Debug…**. Review the selected image, numerical units, calibration, grid, regions, captured plane and unavailable metrics. Configure any [source ranges](rangefilter.md). Complete missing inputs first.
3. For an eligible single source choose **Save preset…** and supply a unique name. Reselect it from the project list to restore the saved choices. Verify the current region and capture a plane if required. **Custom / source defaults** leaves preset mode. **Remove preset** deletes that saved setup, so check the name first.

Presets can override defaults. Native stack presets belong to Batch Statistics. Rounding changes display and clipboard precision. Export the recorded numbers for calculations.

[Read a result](resultswindow.md) · [Check CT and PET settings](calibrated.md)
