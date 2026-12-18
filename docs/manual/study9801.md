# 98.1   Export multiple complete cases

An image export contains research data. Even generic filenames can conceal identifiable content in the voxels or metadata. Confirm authorization before writing copies. End active review, save changes and keep the original files available.

1. Check Case_001 and Case_002. Choose **Advanced… → Export images and segmentations…**. Under **Cases** verify **Selected cases (2)**. **All project cases** changes the scope and requires permission for the contents.

2. Enter **New export folder** or browse to a new name. For this synthetic exercise check **Include case, patient/group, image, segmentation and label names** and **Also export one binary mask per label**.

3. Choose **Export**. Wait for verification. Check the reported location before closing.

![Figure 332. Whole checked cases are the selection unit. Every eligible original and map in those checkpoints can be written.](../assets/manual/c-332.png)

For one chosen image channel or a subset of maps use the individual [File export dialog](exportgroup.md) in a suitable normal workspace. An export of the project and a native image export serve different purposes. NIfTI files alone cannot restore job history, assignments or fusion presentation.

[Read the folders](study9802.md) · [Round trip](study9803.md)
