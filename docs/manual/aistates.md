# 138.3   Read progress and stop safely

| Display | Interpretation and next action |
|---|---|
| Idle / Pending | No live work in this session or no attempt for this row. Look at persistent history before starting again. |
| Preparing | The worker can be preparing inputs, converting data or setting up the attempt. No epoch may be visible yet. |
| Running | Inspect the live message and last recognizable epoch. Do not equate elapsed time with fraction completed. |
| Cancelling | Stop requested. Keep storage available and let the job settle before attempting recovery. |
| Cancelled | Work stopped by request. Check Resume and the persistent log. |
| Failed | Read the first actionable error. Resolve its cause before deciding whether to reuse the attempt. |
| Interrupted | The recorded attempt did not finish normally. Check ownership and compatible checkpoints. |
| Completed | The fit ended successfully. Check Results for validation evidence and Models for deployment eligibility separately. |

**Stop queue after current fold** lets the active fit finish. **Cancel current fold and stop queue** interrupts it and stops subsequent launches. For a single fit use **Cancel training**. Closing an active experiment can result in termination. Read the close prompt and leave it open to continue. There is no general suspend-and-release-memory button.

[Select the queue deliberately](aiqueue.md) · [Read a live or historical log](ailogread.md)
