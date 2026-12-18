# 131.2   Read an engine dataset by example

Suppose the generated ID is 726 and the name is signal. Under nnUNet_raw, the example folder is **Dataset726_signal**. The number is a three-digit value. The name is derived from the Dataset ID. Use the actual folder shown for your run.

| Relative to Dataset726_signal | Meaning |
|---|---|
| imagesTr/pv_0001_0000.nii.gz | First staged case, first image channel. |
| imagesTr/pv_0001_0001.nii.gz | Second channel if configured. Keep the first four-digit case number unchanged. |
| labelsTr/pv_0001.nii.gz | Combined integer target. No image channel suffix. |
| dataset.json | Ordered channel_names, label codes, numTraining and file_ending. |

For a single image role the generated channel name can be PiriViewZScore_image. In the two-target exercise, dataset.json maps background to 0, Branch to 1 and Core to 2. **pv_0001** is an engine identifier. Use piriview_train_input.json in the work root to relate sample IDs back to saved cases.

**Find two faults.** ImagesTr/pv_0001.nii.gz has the wrong capitalization and lacks the channel suffix. labelsTr/pv_0001_0000.nii.gz incorrectly gives a mask a channel index. Rebuild through the associated experiment. Avoid hand edits to managed arrays or manifests.

[Recognize the four folder layouts](aifolders.md) · [Compare the native and learning grids](aigrid.md)
