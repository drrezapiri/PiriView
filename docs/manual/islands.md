# 20.1   Count disconnected elements

**Exercise 9 · Locate the noise before deleting anything.** Use Field and Truth in the [reference setup](lab.md), axial 17. Select **3: Repair** in Segmentation. Finish any stroke or preview first.

1. Choose **Elements…**. The list is ordered by size, largest first. The three rows contain 7,682, 27 and 1 voxels. Double-click a row to locate the element on a supported native view.
2. Select the second row. Ctrl-click the third to add it, or use Shift for adjacent rows. Expect **2 selected · 0.056 mL**. The temporary highlight identifies both pieces. Close to leave all voxels unchanged.

![Figure 81. The two small elements selected. The main body remains outside the selection.](../assets/manual/islandlist.png)

3. Reopen, select the two small rows again and verify the highlight. **Delete selected elements** clears those voxels to background. Confirm only in the practice copy. Expect one element and 15.364 mL. Close and Undo before continuing.

A connection through any shared voxel face joins two parts, including above or below the current slice. Touching only at a corner does not. This six-neighbour rule is independent of growth connectivity. If a piece seems missing, inspect the next slice and use **Refresh elements**. The list has no adjustable connectivity, sort menu or size filter.

[Move instead of deleting](transfer.md) · [Automatic size filtering](filterpieces.md)
