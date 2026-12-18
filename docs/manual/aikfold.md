# 134.2   Generate a five-fold partition

**Tutorial 11 · Make a reproducible partition.** Use the twelve shapes for interface practice. Start with the assigned task. Use a separate Dataset of 50 cases for the [fixed design](aisplit.md).

1. Select **Automatic K-fold cross-validation**. Expand **Advanced**. Set **K / custom partition count** to 5 and **Partition seed** to 42. Apply the task.
2. Open **Partition Definition**. Inspect all five tabs. Check Training and Validation for every case and every related group. With twelve independent cases the validation counts cannot all be equal.
3. Save any intended edits with **Save partition**. Return to the experiment and check that the partition is ready. Save the exact assignments in your research record.

![Figure 438. Partition settings. An explicit count is shown here. The fraction belongs to a single or custom split.](../assets/manual/a-partvalues.png)

**Automatic (recommended)** uses zero in the count field and adapts up to five using independent groups and available categories. Standard K accepts 2–20. Larger K makes validation groups smaller and increases the number of fits. A seed in 0–2,147,483,647 changes allocation, with no guarantee of better balance.

If a category has too few independent groups, reduce K or reconsider the grouping design. Never separate visits from the same subject to fill a fold.

[Assign variables in Preprocessing](aitask.md) · [Edit, regenerate or use one split](aieditfold.md)
