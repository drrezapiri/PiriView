# 22.1   Create a masked image

**Exercise 13 · Retain only the larger sphere.** Start in Standard Viewer with [Field and Truth](lab.md). A visible overlay adds colour to unchanged image values. **Mask Volume** creates new numerical data and a separate copy of the selected labels.

1. Select **Field** in the series list. Choose **Mask Volume** on the toolbar. Check the source at the top and set **Segmentation** to Truth.
2. Use **Clear Selection** and tick only Sphere. To retain a union tick several labels from this map or use **Select All**. These checks are independent of tree visibility.
3. Review **Output series name**, leave **Crop to selected region** checked and choose **Create**. Wait for confirmation. Choose **Cancel / Close** when finished and open the new series.

![Figure 94. The original selection and the dialog. Only the green sphere contributes to this result.](../assets/manual/maskchoose.png)

Expect a new 11-slice series. If the list is empty, verify the selected series and membership. If creation fails check that the selected labels contain actual voxels inside the source. A name or an empty label alone gives no region.

The image and copied segmentation can be inspected independently. Editing that copy later cannot bring back source intensities outside the creation mask. Recreate from the original if you need more space.

[Check values and positions](validity.md) · [Save and export](bundle.md)
