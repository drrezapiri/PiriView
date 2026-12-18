# 144.2   Recognize an external result directory

**Alternate route for Tutorial 18.** Suppose a colleague sends an nnU-Net v2 results folder for one CT input. Inside Dataset726_signal, a typical result directory is **nnUNetTrainer__nnUNetPlans__3d_fullres**. Read these paths relative to that directory.

| Entry | Purpose |
|---|---|
| dataset.json | Channel names, file ending and integer label mapping. |
| plans.json | Named configuration, image reader, preprocessing and architecture. |
| fold_0/checkpoint_final.pth | Explicit weights for fold 0. Other numbered fold directories carry their own checkpoints. |
| fold_0/validation/summary.json | Optional evaluation evidence. Its presence does not link a score to a particular selected checkpoint. |

Choose **Import folder…** on the result directory or a containing directory with eligible immediate results. Discovery reads bounded metadata and examines up to 512 immediate entries. It recognizes trainer__plans__configuration and trainer__plans_configuration when consistent with metadata. Unpack additional wrapper folders first. Do not substitute imagesTr, a lone .pth, an arbitrary PyTorch state dictionary or an unrelated archive.

If discovery fails, locate the actual plans and dataset JSON beside the numbered fold folders. Confirm the result naming and configuration with the trainer. Obtain the original files rather than editing class names to make the folder appear compatible.

[Import an intact PiriView package](aiimport.md) · [Select configurations and checkpoints](aiexpick.md)
