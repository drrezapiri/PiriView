# 113.1   Save and reopen a calculation preset

On **Calculation**, choose a named **Statistics preset** if one is available. Inspect the metrics and range settings before adopting it. A named preset can override the usual source defaults. Confirming manual options returns control to the options you just set.

## Exercise · Transfer the 100–120 filter

1. Configure the [filtered run](blockfilter.md) on A. Select Whole volume, the image channel, both bounds and the desired measures. Choose **Save calculation preset…** and use a descriptive JSON filename such as **Block100to120.json**.
2. Close Statistics. Check B and C, reopen Statistics and choose **Open calculation preset…**. Load the file. Verify the channel order, scope, metrics, histogram and filter settings.
3. Inspect the saved case tree afresh. A portable preset omits case-specific segmentation and label bindings. Select Ref Block on B and C. Run and confirm zero qualifying samples on each.

Use a regular PiriView preset file of the correct kind, up to 1 MiB. A workbook, export preset, symbolic link or edited invalid record will not load. If a role is missing, verify the project and source assignments before rebuilding the settings.

[Distinguish three numerical selections](blockrangecheck.md) · [Choose between palette and saved run settings](blockreuse.md)
