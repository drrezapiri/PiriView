# 119.2   Export separate files with fewer columns

Choose **Separate file per case in a NEW folder**. Clear **Include recorded case, patient/group, image, segmentation and label names**. Clear **All metrics calculated in the saved run**, then tick Region positions, Volume and Mean.

![Figure 402. Save these choices as a reusable export preset or open an earlier layout.](../assets/manual/b-percase.png)

1. Choose at least one table and one explicit metric. **Save export preset…** writes JSON. **Open export preset…** restores display columns, names, tables, measures, format and organisation.
2. Click **Export run…**. Enter a new folder name under a writable parent. Expect **manifest.json** with status, file and checksum per case, and numbered packages such as **case_001.zip**.
3. Reconcile all entries by Case ID, including failed cases. A package can contain status information without usable measurements.

> Case, Patient / group, Series, Segmentation and Label are optional display columns. Calculated at (UTC) is independent. Suppressing names leaves identifiers and provenance. Review the actual payload before any transfer.

[Build a combined workbook or CSV package](blockexport.md) · [Locate measurements and provenance in the ZIP](blocktables.md)
