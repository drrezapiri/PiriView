# 94.1   Watch the saved-case calculation

Check the cases, roles or pair direction, scope, settings and expected count. **Run selected cases** creates a job with the application version, plan, ordered case identities and checkpoint IDs and digests. It can save an active case first. Each case is verified and prepared independently.

![Figure 319. The progress dialog reports the current case. Cancel requests a stop at a safe boundary.](../assets/manual/c-319.png)

| Status | Meaning and response |
|---|---|
| pending | Awaiting processing. It can remain pending after an interruption. |
| running | Processing was recorded. After an abnormal interruption verify the project and job before resuming. |
| succeeded | A result and digest were saved. Check individual metrics for missing values. |
| failed | Read Reason. A case-level failure can leave later cases free to run. |
| cancelled | Work stopped during this case. Earlier complete results remain. |
| changed | The current checkpoint differs. Start a new run for the new inputs. |

A verified successful case can be passed over on resume without a separate skipped status. Plan, permission or storage failures can block the whole operation. Do not edit job files or remove locks to force progress.

[Interrupt safely](study9402.md) · [Repair one case](study9403.md)
