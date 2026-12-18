# 156.6   Recover a partial cohort or broken pipeline

**One component missing.** Check the exact package ID, version, component and digest. Restore the authorized original or use **Duplicate / configure…** with an eligible replacement. If an import needs a parent, install the earlier revision first.

**A later stage stops.** Read the failing stage ID and [selection rule](aiplane.md). Check target naming, occupancy, geometry and the plane model. A full workflow retry starts again. No accepted intermediate output can be recovered from a failed run.

**Some Batch cases remain unfinished.** Read Reason, the saved setup and input checkpoint in history. If those are unchanged select eligible rows and use **Resume / retry selected rows**. Complete the separate review of each pending set. For changed inputs begin a new reviewed run.

**No comparison appears.** Open [Statistics through the manager](blockpredstats.md) using accepted predictions. Check both stored segmentations, labels and group mapping. Missing predictions remain missing.

**Cannot export results.** Select the intended retained run, use **Export run…** and choose a new writable name. Close a workbook locked by another program. Distinguish an export failure from a metric that was never requested. Use the [comparison export lesson](aiexcel.md) to identify the required tables.

[Recover a failed prediction or transfer](aihelppredict.md)
