# 137.3   Edit and preserve a recipe

1. Select **Custom recipe**, choose **Configure** and name the recipe (1–128 characters). Pick Rotation, press **Add**, then add Gaussian noise. Highlight one row to edit it.
2. Set **Enabled**, **Probability** (0–1) and the ordered lower and upper limits. Choose **Move up** or **Move down** to change order. **Remove** deletes the selected operation. **Reset operation defaults** restores that operation’s initial values.
3. Use **Seed policy** to keep **Automatic / recommended** or choose **Explicit seed** (0–2,147,483,647). The automatic value is tied to recipe identity. Folds can receive derived seeds.
4. Choose **Save settings** to attach the recipe or **Revert settings** to discard edits. Review **Details** before training.

![Figure 449. Two illustrative operations in the editor. The controls below the table apply to the selected noise row.](../assets/manual/a-recipe.png)

Use **Recipe / preset** and **Load preset** to bring settings into the editor. **Save as preset** and **Duplicate preset** allow reuse. **Rename preset** and **Delete user preset** manage editable copies. A saved experiment snapshot is independent of subsequent preset edits.

[See what must move with the target](aishowaug.md) · [Set meaningful perturbation ranges](aiintervals.md)
