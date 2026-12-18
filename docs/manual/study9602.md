# 96.2   Compare two runs without losing provenance

**Read the saved record.** The case name, recorded role and label choices, settings, original checkpoint digest and values describe the calculation at execution. Present-day source availability, permission checks and freshness can change. They cannot turn an old result into a new one.

![Figure 327. After saving a changed Case_001, the new job points to the new checkpoint. Check the prefix against your original run.](../assets/manual/c-327.png)

Comparison history retains cohort snapshots. Select the intended entry, including its creation time, before exporting. A retry can add another summary. **Per-case comparison** shows Case, Reference label, Comparison label, the seven overlap values, three surface values, Tolerance (mm) and Status. A dash may mean unreported, unavailable or absent in a historical run. Read its tooltip.

The result tabs are read-only. For sorting, filtering or a side-by-side run comparison, export both jobs. Match Case ID, source and region or explicit label pair, metric version and scope. Check which checkpoint changed. For a settings-only experiment require identical input digests.

Do not attempt to open old case files by rearranging the managed folders. Preserve an independent snapshot before planned revisions.

[Workbook keys](study9704.md) · [Reproduce a run](study10101.md)
