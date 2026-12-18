# 139.2   Recover a stopped attempt

**Tutorial 16 · Continue interrupted work.** Start with the same Dataset, experiment configuration, output tree and engine. Use an existing stopped attempt. Do not interrupt a functioning job for this exercise.

1. Reopen **Run**. Select the row and read the last log message. Resolve lost storage, resource or environment problems. Check the **Resume** column.
2. For an eligible Interrupted, Failed or Cancelled row choose **Resume selected fold**. The service checks ownership and compatibility. It looks for eligible final, latest and best files in that order. There is no arbitrary file picker for this operation.
3. Follow the active row and confirm that the log concerns the intended attempt. Review the result when it finishes. Then use **Pending folds** to schedule untouched work.

If the service reports **Fold 0 has no verified compatible checkpoint to resume**, keep the entire attempt. Restore its original files including the matching .piriview.json ownership evidence if available. A checkpoint copied from another experiment does not satisfy this requirement.

**Restart / retry selected fold** asks before starting from scratch. Prior logs and checkpoints remain in the previous attempt. Repeating an expensive fit is a real consequence. For a different configuration, create a separate study instead.

[Distinguish three checkpoint files](aickeep.md) · [Move an experiment without losing meaning](aicontinue.md)
