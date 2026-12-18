# 131.1   Recognize the four folder layouts

These are different entry points. Keep folder names and capitalization intact, including on a case-insensitive computer.

| You have | Where to use it |
|---|---|
| NIfTI originals, label maps and names | Use Batch import. A label sidecar supplies the names for an integer segmentation. |
| PiriView .piridataset | Open a published portable version in AI Experiment. Keep its saved case and source material together. |
| nnUNet_raw | Engine workspace. Under a dataset folder, imagesTr contains channels, labelsTr contains one target per sample and dataset.json declares the mapping. |
| nnUNet_preprocessed | Derived plan and arrays for fitting. Keep the fingerprint, plans and partition evidence. |
| nnUNet_results | Fitted configurations and fold directories. A trained configuration directory can be considered for [external import](../EXTERNAL_NNUNET_IMPORT.md). |

**Common mistake.** Selecting imagesTr in **Open dataset…** cannot recover PiriView roles, snapshot identities and saved checkpoints. For external NIfTI material begin with a Batch project and publish it.

Upstream examples may place prediction inputs under imagesTs. This preparation route writes training and validation samples under imagesTr. New viewer predictions start from an original image. Do not move your held-out subjects into the training tree.

[Recognize unusable training cases](aiexclusions.md) · [Read an engine dataset by example](airaw.md)
