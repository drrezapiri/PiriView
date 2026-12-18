# 80.1   Identify the checkpoint in a calculation

**Batch exercise 8 · Trace a number to one revision.** Open Signal study with its twelve unedited cases. Use the whole-volume configuration in [exercise 12](study8603.md). Work on a second project copy if you intend to change the segmentation.

1. Save committed changes in Batch Review. Return to the manager. Check the cases, choose **Statistics…** and calculate Reference → Core. In **Cases** read the Checkpoint prefix for Case_001.

2. Choose **Export run…**. In Cases find the full Checkpoint ID, Checkpoint SHA256, Case ID and Run ID. Locate the same Run ID in Results.

3. Record the role, segmentation and label. Keep the saved job and project together with the original files.

![Figure 278. Job history shows a shortened checkpoint identity. Use the complete exported identifiers for matching.](../assets/manual/c-278.png)

**Check.** One Case_001 result for Volume has value 2,000 mm³. Its run ID identifies a case result within the job. A name alone cannot identify that revision. If two rows seem equivalent, inspect Scope, Source key and Region key before comparing.

[Edit experiment](study8002.md) · [Recorded jobs](study9601.md)
