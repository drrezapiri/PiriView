# 97.3   Control layout, identifiers and presets

![Figure 330. The per-case CSV option requires an unused destination folder.](../assets/manual/c-330.png)

**Separate file per case in a NEW folder** requires a new folder name under a writable parent. Expect case_001.xlsx or case_001.zip and successive numbers in job order. A manifest records job identity, settings, case IDs, statuses, filenames and hashes. The sequence number is not a permanent case identifier.

**Tables.** Choose at least one of Summary, Results, Per-slice or Histograms. Unavailable table content is not reconstructed. **Optional columns** include Case, Patient / group, Series name, Segmentation name, Label name and Calculated at (UTC). **Include recorded case, patient/group, image, segmentation and label names** governs display names. Stable IDs, units, status, scope, missing reasons and provenance remain sensitive.

Clear **All metrics calculated in the saved run** to select a subset. Metric choices come from recorded results. A preset can show a choice marked **not recorded in this run**. Remove the unavailable choice or calculate the metric in a new job.

Choose **Save export preset…** and **Open export preset…** to reuse these settings. Review the destination separately. Changing an export preset never changes the calculation. Check every sheet and companion file for identifiers before sharing.

[Calculation settings](study8602.md) · [Interpreting missing data](study9302.md)
