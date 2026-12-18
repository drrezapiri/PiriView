# 134.4   Repair a partition without leaking cases

![Figure 440. Editable custom assignments. Training and Validation apply to the current tab.](../assets/manual/a-assignments.png)

**Example.** A case was held out in two validation tabs. In a standard five-fold design it must be held out exactly once. Go to the intended tab, then inspect its assignments in the remaining four. If preserving a custom repeated split, record that decision and count repeated observations explicitly.

| Symptom | Recovery |
|---|---|
| A case has no assignment | Fill every row in each partition. Keep both training and validation nonempty. |
| Related cases cross the split | Align all patient/group members. Check the optional Group field as well as the patient key. |
| A label has no training positives | Examine case-level coverage and distribution. Reconsider K or the cohort before launching. |
| Old assignment controls are locked | Check active work and legacy held-out membership. Preserve the old study and configure a clone. |

A partition can be accepted structurally while remaining unsuitable for the scientific question. Review acquisition sites, repeated visits, class prevalence and scanning protocols in each partition before finalizing it.

[Edit, regenerate or use one split](aieditfold.md) · [Understand the planning step](aifingerprint.md)
