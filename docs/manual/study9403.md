# 94.3   Restore a failed case and retry

**Batch exercise 22 · Isolate an input failure.** Use only a disposable copy registered from its own Batch/Cases folder. Save the project. Preserve the exact bytes of Case_002_Signal.nii.gz.

1. Temporarily move that file outside the study. Run the same quantitative plan. Inspect **Cases → Reason**. Eleven other cases succeeded.

2. Restore the exact file to its original path. Select the same job. Choose **Resume / retry**. The job checks each original, verifies successful result files and attempts remaining work.

![Figure 322. Case_002 reported “Missing or changed original source files”.](../assets/manual/c-322.png)

![Figure 323. The restored file allowed the same job to complete. Its Core mean was 122.5.](../assets/manual/c-323.png)

**Check.** Twelve successes. The Statistics control retries the job. Highlighting one row does not limit it to that row. If Case_002 has instead been edited and saved, use a **new** calculation on its current checkpoint. Retry cannot adopt a changed case or new settings. A retained comparison file may also require a new job to avoid overwriting it.

[Review recorded results](study9601.md) · [Common faults](study9502.md)
