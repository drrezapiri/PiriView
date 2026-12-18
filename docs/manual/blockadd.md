# 103.1   Build one proposal from three files

In the manager select **Add items… → Add image + segmentation…** and choose the three NIfTI files from A together. **Add files…** reaches the same review. **Add folder…** scans a directory recursively. Check its contents first.

![Figure 342. Three entry points lead to source review.](../assets/manual/b-addmenu.png)

![Figure 343. In the source pane both segmentation rows refer to SignalA. The bracketed source description alone does not determine the chosen role.](../assets/manual/b-sources.png)

1. Find **SignalA** in Logical sources. Set its role to **Image**. Its own reference control is inactive.
2. Set RefA and TestA to **Segmentation only**. In both **Primary reference** boxes explicitly choose **SignalA.nii.gz**. If the names are clipped, expand the panel and inspect the row tips.
3. On the right, expand the proposed item. Expect one parent with three sources. Edit the parent name to **Case A**. A separate parent for a mask indicates a different relationship.
4. Use **Add source files…** or **Add source folder…** to supply a missing companion before confirming. Recheck the proposals after changing roles or adding sources.

> A logical source can represent many DICOM files. If a series is incomplete, rescan the entire series together. Adding the missing slices later to an existing series in this draft is blocked.

[Create the project and its channel template](blocknew.md) · [Inspect the proposed case in three planes](blockpreview.md)
