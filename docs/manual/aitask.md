# 134.1   Assign variables in Preprocessing

**Continue Tutorials 7–8.** With Signal baseline selected, choose **Preprocessing**. The task editor appears for a new configuration. Use **Edit inputs and validation** to reopen it later. Scroll inside the editor if its lower controls are hidden.

1. Review **Variable**, **Type** and **Role**. An initial image and segmentation may be selected automatically. Set image to Input. Assign both Branch and Core to Target.
2. Use Ignore for unused variables. Reserve Group and Stratify for partition control. Use Report only for available descriptive fields that must stay out of learning.
3. Open **Advanced** and inspect the partition choices before using **Apply task and generate partition**.

![Figure 437. Task editor with both foreground classes selected. The roles determine the actual inputs and target order.](../assets/manual/a-roles.png)

A field may be listed because it exists in only some cases. A saved task is broader than an executable model. Text fields generally offer Report only and Ignore. Local nnU-Net accepts image inputs and segmentation targets. A numeric field selected as Target cannot turn it into a regression trainer.

[Locate the configuration and protect work](aistore.md) · [Generate a five-fold partition](aikfold.md)
