# 60.2   Build a mask from Thoracic

**Lung exercise 7 · Recover the anatomical outline.** Use [exercise 6](lungimport.md) in Standard Viewer. Display the original Thoracic, Ax 29, Slab Off. Hide Sides so you can test your own work.

1. Open **Segments → + New segmentation**. Name it Outline. Use **+ New label** to create Both. Select this unlocked label.
2. Choose **Semi-automatic → Threshold · slice / 3D**. Set the HU range from −800 to −680, **Whole volume** and **Add**. Choose **Apply 3D** once.

![Figure 213. The filled areas and the applied count. Only the artificial lung interiors fall in this range.](../assets/manual/l-outline.png)

3. Expect 80,072 added voxels. Alternate Outline and Sides and inspect all three planes. If exterior air is included, undo, verify Thoracic and restore the bounds. Save the corrected result.
4. For the default workflow continue using Sides to retain the separate regions. To practise with Outline instead, choose Both in Mask Volumes.

This range exploits the construction of this file. It has no clinical meaning. The anatomy threshold and the later overlay cutoff solve different problems.

[Other methods](lungmethods.md) · [Threshold controls](rangecheck.md) · [Mask Volumes](lungmask.md)
