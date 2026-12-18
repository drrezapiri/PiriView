# 51.6   Check one edit against the native mask

Use a disposable Focal case with FocalMask, a vertical path and the 48 mm section. Select Lumen and show the label. Confirm that the original Ax 105 and the section both pass through the centre. Set an orthogonal field around 18 mm.

1. In the Segmentation palette choose **Manual → Eraser**. Set **Diameter** to 2 mm. Place the cursor at the centre of the 6 mm circle.
2. Drag about 1 mm to the right in the section and release. A small hole should appear inside the blue disk. Look for its counterpart on Ax 105. The image intensity remains unchanged.
3. Click segmentation **Undo**. Verify the filled disk returns before leaving the exercise. If the hole remains, check that you used the segmentation history and selected the correct case.

![Figure 196. The same section before and after the short stroke. The green ring indicates the eraser footprint.](../assets/manual/v-erase.png)

The scripted stroke changed 31 native label voxels. Undo restored the entire array byte for byte. Your count can differ with endpoint placement. The purpose of this exercise is to check the editing plane and recovery, not to match a stroke count.

A hole at the path centre can invalidate a profile sample and prevent single-polygon conversion. Never use an altered practice mask as the original reference.

[Brush behaviour](footprint.md) · [Boundary conversion](outlinev.md)
