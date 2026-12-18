# 133.2   Choose and inspect the training cohort

**Tutorial 10 · Explain which cases will enter a fit.** Start on Dataset. Compare the visible count with your saved subject list.

1. Read **Case**, **Images**, **Segmentation labels**, **Coverage** and **Geometry**. Select a row and expand **Details**. Confirm the associated image roles, reference and coverage against the intended saved case.
2. Compare the list with the twelve-case teaching plan, or with all 50 Development IDs for the separate split design. The number of rows differs between exercises.
3. Use **Experiments** to select the configuration. In **Preprocessing** assign the variables and define Training and Validation. Inspect each partition before starting a job.

![Figure 434. The Dataset view after experiment creation. Highlighting one case exposes information about it.](../assets/manual/a-tab0.png)

**Membership matters.** A highlighted row is not a training filter. Publish a different subset in Batch to change study membership. If a reference is incomplete, exclude it upstream and document the reason. Keep the independent test cohort out of the published development version.

[Navigate the eight stages](aiopen.md) · [Save, clone, rename and delete](aiexplist.md)
