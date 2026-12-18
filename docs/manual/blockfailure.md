# 118.3   Recover a missing original without mixing revisions

Read the exact reason in **Cases**. For this demonstration the original SignalB file was temporarily unavailable in a disposable copy. The other cases completed independently.

![Figure 398. A and C succeeded. B failed verification before its measurement could be trusted.](../assets/manual/b-failed.png)

1. Check that the storage location is connected and readable. Compare against the recorded source. Restore the exact original bytes to the expected location from a verified copy. Avoid substituting another acquisition or re-encoding a NIfTI.
2. Reopen the project if required. Confirm access to the selected cases and retry the original job. In the exercise the same plan then completed all three cases.
3. Check all rows again. A repaired input does not guarantee that another source, label or channel is usable.

For a **missing or ambiguous source channel**, compare the [role mapping](blocksource.md) with the actual originals. A different saved mapping requires a new plan. For a memory limit reduce the selected workload where appropriate. Fewer cases alone cannot shrink one oversized image.

> Keep failed and excluded cases in the study record. Record the reason before calculating a completion rate.

[Resume after cancellation](blockresume.md) · [Choose when to start a new job](blockchanged.md)
