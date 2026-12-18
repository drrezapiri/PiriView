# 135.2   Prepare the first experiment

**Tutorial 12 · Prepare the learning grid.** Start with Signal baseline, its [saved partition](aikfold.md), the published teaching Dataset and a configured Local nnU-Net. You can inspect the options before installation. Running preparation requires a working engine and free disk space.

1. In **Preprocessing**, confirm the task, image input and partition count. A green partition does not indicate prepared images.
2. Open **Advanced**. Keep **Z-score normalization**. The alternative **None** exists in the editor but the local worker requires the training z-score declaration.
3. Review the [configuration](aiconfig.md) before committing disk space. Return here and choose **Run preprocessing**. Leave the Dataset mounted and watch the message change.

![Figure 442. The partition is ready. Image conversion and preprocessing are still outstanding.](../assets/manual/a-inputmap.png)

![Figure 443. Enlarged normalization control. Cancel applies to active work.](../assets/manual/a-norm.png)

Expect a ready indication for this representation. If the task is saved but the button stays unavailable, check for image inputs, segmentation targets, an active operation or an absent configuration. Read **Details** for the selected backend and settings before changing any files.

[Understand the planning step](aifingerprint.md) · [Follow the values through conversion](aiconversion.md)
