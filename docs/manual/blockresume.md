# 118.2   Resume after cancellation

To observe interruption, run the three quantitative cases and use the progress dialog’s Cancel control if time permits. The small practice volumes may finish first. This example interrupted the second case after A had been stored.

![Figure 396. A succeeded, B was cancelled and C has yet to start.](../assets/manual/b-cancelled.png)

1. Reopen the same project in the original software version. Confirm no calculation is still active. Select the interrupted entry below the settings.
2. Choose **Resume / retry**. PiriView rechecks saved checkpoints and original sources, including completed cases. A valid completed result is reused. Eligible unfinished cases are processed.
3. Inspect the new status and reasons. In the example A retained its result digest while B and C finished.

![Figure 397. The same three checkpoint identifiers after resuming.](../assets/manual/b-quantdone.png)

Changing the visible plan does not revise an existing job. Choose **Run selected cases** for a new plan or software version. Avoid concurrent retries and leave the project’s managed files intact.

[Read a job before acting on it](blockjobs.md) · [Recover a missing original without mixing revisions](blockfailure.md)
