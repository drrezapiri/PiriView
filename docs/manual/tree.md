# 15.3   Find the active editing target

![Figure 61. Upper controls and tree at left. The action strip below the tree appears at right. Focus is active.](../assets/manual/segments.png)

**+ New segmentation** creates a separate map for the active series. Expand its parent and use **+ New label** to create an empty class. The highlighted child row supplies the editing target. **Mode** switches between Manual, Semi-automatic and Post-processing. Scroll down to find the tree under a long tool panel.

| Control | Effect |
|---|---|
| Left tick and Lock | Show or hide across shared views. Lock protects against edits, deletion and additive overlap. A hidden unlocked label can still be overwritten. |
| Pencil and palette | Rename segment (F2) and Segment color change the selected label without changing its code. |
| Bin and arrows | Delete segment clears its voxels and label after confirmation. Undo and Redo step through segmentation edits. |
| Information | Segmentation details shows origin, creator and applicable prediction history. |
| Elements… and Export segmentation… | Inspect or move connected pieces, or write a separate file using the export menu. |

The tree uses ticks and buttons. It has no general duplicate, reorder, parent-delete or right-click merge command. It draws filled overlays with stored opacity (default 45%). No per-label opacity or outline switch is exposed here. ROI fill and 3D surface opacity affect other displays.

[Check protection](protect.md) · [Export](writeout.md)
