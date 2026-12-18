# 94.2   Interrupt and reopen a calculation

**Batch exercise 21 · Observe partial completion.** Use Signal study with the [five measures](study8603.md). Save other work. The supplied Interrupted.zip preserves the intermediate result if the local run finishes too quickly.

1. Choose **Run selected cases**. While processing the second case choose **Cancel**. Wait for the current safe boundary. Do not close the process forcibly.

2. Select the job and inspect **Cases**. Export the partial record before resuming if the interruption itself matters.

![Figure 320. This controlled stop left one succeeded, one cancelled and ten pending. The stopping position depends on timing.](../assets/manual/c-320.png)

3. Close and reopen the same project in the original application version. Check the same cases. Return to Statistics, choose the incomplete job and **Resume / retry**.

![Figure 321. The reopened job finished with all twelve cases successful.](../assets/manual/c-321.png)

**Check.** The first result is retained after verification. Completion counts can differ if cancellation arrived between cases. A job that already finished needs no retry. Recovery requires readable job records, original sources, compatible software and unchanged checkpoints.

[Changed inputs](study8003.md) · [Failure recovery](study9403.md)
