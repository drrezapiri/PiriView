# 136.3   Select specific training planes

**Optional exercise.** Suppose annotation is complete only on one selected axial section per case. Whole-volume training would treat unmarked neighboring sections as background. Decide on a plane protocol first.

1. In Batch Workspace add a Text case field for the plane. On an eligible original image in a standard orthogonal view use **Copy slice metadata** from the context menu. Paste the complete record into that case’s field. Save and repeat for each case before publication.
2. Publish the Dataset with the text and matching complete native volumes. In **Training Setup** select **2d**. Change **2D data representation** from **Whole volume — slice-wise** to **Selected slices from case fields**.
3. Check one or more distinct **Selected slice fields**. Read the summary, save and prepare. Keep all samples from a case together across folds.

A record binds image identity, content and geometry to an axis, zero-based position, count and physical location. For slice 9 of 19 the normalized index is 9 / 18 = 0.5. A number typed alone is insufficient. Every case needs a valid sample. Mixed axes, stale positions and mismatched targets can block preparation. Recapture metadata on the actual source and publish again. An annotation on a selected plane must still be complete on that plane.

[Compare networks on the same case](aiconfigkind.md) · [Set compute, epochs and batch size](aifit.md)
