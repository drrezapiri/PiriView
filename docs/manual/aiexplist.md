# 133.3   Save, clone, rename and delete

In **Experiments** select one row. Read **Experiment**, **Task / Model**, **Status**, **Partition**, **Preprocessing** and **Run** together. A configured task may still require preprocessing. Expand **Details** to inspect saved information for the selected experiment.

![Figure 435. Experiment actions below the table. These controls belong to the Dataset you opened.](../assets/manual/a-bookmarks.png)

- **New experiment** starts an independent definition. Choose a descriptive name of 1–128 characters. The collection permits up to 100 experiments.
- **Clone experiment** copies the selected configuration into a new identity and output location. Use it to change one decision while keeping the parent. Shared compatible preprocessing can be reused. Completed runs are separate.
- **Rename experiment** changes the display name. Keep the experiment ID in your log so a name change does not break the study key.
- **Save experiments** writes the collection. Committed changes can save automatically. Unsaved training and augmentation forms require their own Save settings.
- **Delete experiment** can terminate active work and remove owned logs, checkpoints, outputs and model references. Clones, the Dataset and shared preprocessing remain. Cancel if you still need continuation evidence.

![Figure 436. The second teaching design inherits the configuration. Neither row has a completed training run.](../assets/manual/a-cloned.png)

[Choose and inspect the training cohort](aicases.md) · [Locate the configuration and protect work](aistore.md)
