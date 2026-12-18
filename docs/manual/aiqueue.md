# 138.2   Select the queue deliberately

![Figure 451. Selecting a row for inspection and checking Train for execution are separate actions.](../assets/manual/a-runfolds.png)

| Scope | Which work will start? |
|---|---|
| All folds | Pending fits and eligible resumable interruptions. Completed work is skipped. Attention states can block the queue. |
| Pending folds | Only untouched fits. Useful while investigating an earlier failure. |
| Selected folds | Use the **Train** boxes to include specific rows. The same eligibility rules still apply. |

Try selecting Fold 2 in a five-fold plan. The highlight selects its history for reading and individual actions. To queue only this pending fit switch to **Selected folds** and check only its Train box. Inspect eligibility before starting. A greyed action can indicate preparation is outstanding or a different job owns the experiment.

**Continue training** appears once a row has left Pending. It builds an eligible queue. It does not extend an already completed schedule. For a single split expect **Run / Status** and run-specific actions. Custom plans refer to partitions. The service works through the queue sequentially. Queued rows need not have an active worker or an epoch yet.

[Read the readiness panel](airun.md) · [Read progress and stop safely](aistates.md)
