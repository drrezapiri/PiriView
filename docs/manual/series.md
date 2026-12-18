# 10.1   Manage the series list

**Standard Viewer** keeps a list of loaded series on the left. Hover over a thumbnail for its series number, modality, description and slice count. Check the information strip above the viewer after assignment. This is a working list. To distinguish similar entries from different studies compare their identifiers in **Series details…**.

## Change the display safely

Select a cell first, then double-click a thumbnail. The new image replaces that cell's display. Other cells can still show the previous source. Highlighting a row alone is insufficient. Standard Viewer has no general thumbnail drag-to-cell operation or rename command for original images. Choose a descriptive name when creating a fusion.

For a grouped masked result, click the arrow or use **Right** and **Left** to expand and collapse. **Space** toggles the group. **Left** from a child returns to its parent. Inspect the CT and overlay layers separately. **Copied segmentation** opens the segmentation palette. Right-click a masked result for **Export masked result…** when offered.

![Figure 26. Left, the source menu. Right, removing Practice base would also remove two fused series made from it. Both have the default name.](../assets/manual/dependencies.png)

## Read the removal confirmation

1. Save a separate project copy. Close any detached 3D window. Right-click the unwanted source and choose **Remove series…**.
2. Check affected cells and all dependencies. Removing a source can empty cells, remove derived series, measurements and vessel paths, clear a saved 3D selection and delete masks without another owner. Shared masks listed for preservation remain, but affected segmentation edit history can be lost.
3. For this demonstration choose **Cancel**. Use **Remove series** only after checking the list. Original files stay on disk. To recover workspace edits, reopen the saved copy before overwriting it.

[Source metadata](headers.md) · [Calibration](calibration.md) · [Manage a fusion](paircare.md)
