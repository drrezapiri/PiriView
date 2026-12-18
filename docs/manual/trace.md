# 16.1   Paint and correct a boundary

**Exercise 1 · Make a first mask.** Open **Thorax.nii.gz** alone as Image, with CT confirmation off. Select axial image 33/65 in Standard Viewer, Slab Off.

1. Choose **Segmentation → Manual**. Use **+ New segmentation** to make Practice. Select it, choose **+ New label** and name it Spine. Select Spine, show and unlock it, then use **Segment color** to choose turquoise.
2. Choose **Brush**, set **Diameter** to 14 mm and drag left to right inside the bright posterior ring, near row 152 and columns 117–126. Release to commit. The centre should now be filled.

![Figure 63. A 14 mm stroke on the left. A smaller eraser trims its upper margin on the right.](../assets/manual/stroke.png)

**Exercise 2 · Correct a stroke.** Keep Practice open on the same image.

1. Choose **Eraser** and 4 mm. Drag along the upper edge near row 145. Release. Only the selected label should shrink.
2. Use **Undo segmentation action** and **Redo segmentation action** to compare the two boundaries. Start another stroke and press **Esc** before release to abandon it.
3. If nothing disappears, check the active child and slice. If a neighbouring unlocked class was painted over, undo the paint stroke. Erasing it now would expose background.

[Add another label](extend.md) · [Protect a label](protect.md)
