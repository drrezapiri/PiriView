# 134.3   Edit, regenerate or use one split

![Figure 439. Each tab is one fit. Compare the role of the same subject across tabs before running.](../assets/manual/a-partition.png)

**Single Training/Validation split** creates one fit. The initial validation fraction is 0.20. The range is 0.05–0.95 in steps of 0.05. Increasing it withholds more groups from training. Allocation rounds up within strata while retaining training groups, so measured case fractions may differ.

**Custom / Manual** allows 1–20 partitions. Choose **Edit assignments**. In each tab set every case to Training or Validation. For the 50-case design, use Validation only in the tab indicated by subjects.csv for each subject. Compare the final ten validation IDs per tab against the CSV. Choose **Save partition**.

A change that breaks standard K-fold structure can prompt conversion to Custom / Manual. **Generate automatically** can replace the displayed draft. **Close** is not a save operation. Legacy held-out assignments are protected. Clone and reapply the task for a new design.

[Generate a five-fold partition](aikfold.md) · [Repair a partition without leaking cases](aifolderror.md)
