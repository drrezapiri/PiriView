# 118.1   Read a job before acting on it

Open **Statistics…** in the project used for the calculation. The job selector above **Cases** identifies stored work by time and completion or comparison details. Selecting a job changes what you inspect and export. Verify that selection after every new run.

![Figure 395. The three saved revisions completed. Resume and Export operate on the selected history entry.](../assets/manual/b-finished.png)

| Case status | What it means |
|---|---|
| pending | Awaiting processing. |
| running | Processing was started. Check whether a worker is still active. |
| succeeded | A saved result is available. Inspect individual measurement status too. |
| cancelled | Processing stopped in this case. Later cases may remain pending. |
| failed | Read the reason and check the affected input. |
| changed | The saved revision no longer matches the job. |

Keep the case ID, checkpoint, result identifier and software version together. The short checkpoint in the interface helps identify a row. Use full identifiers in exported records when reconciling two projects or two runs.

[Account for every case behind a summary](blockexclusions.md) · [Resume after cancellation](blockresume.md)
