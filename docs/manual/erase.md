# 6.2   Erase, undo and inspect

The cursor circle shows the physical diameter of the tool. A stroke changes the editable labelmap when you release the mouse. **Esc** cancels a stroke still in progress.

![Figure 16. A 14 mm brush stroke on the left. A 6 mm eraser removes a small area on the right.](../assets/manual/strokes.png)

1. Keep **Spine** selected, choose **Eraser** and set **Diameter** to **6.0 mm**. Drag over the right end of the turquoise area. Release and check the gap.
2. Choose **Undo segmentation action** below the tree. The gap should fill. Choose **Redo segmentation action** and check it returns. With segmentation editing focused, use **Ctrl+Z** and **Ctrl+Y** for the same actions.
3. Toggle the check beside Spine. Only the overlay should disappear. Show it again and inspect nearby slices.

![Figure 17. The highlighted child is editable. The left tick controls visibility. Lock protects a label from edits.](../assets/manual/label.png)

Painting can replace other unlocked labels within the same segmentation. Save before extensive edits. **Save Project** keeps committed edits with the workspace. To write a separate labelmap, select the label and use **Export segmentation…**. Choose the whole segmentation to retain label numbers or a binary mask for one label.

[Check the saved work](save.md) · [Export options](../OPEN_IMPORT.md)
