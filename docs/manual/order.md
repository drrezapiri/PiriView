# 21.3   Separate a neck or bridge a gap

Return to [original Repair](processing.md) before each comparison. Choose **True 3D**, **Radius** 2 mm, then **Apply**. Each combined operation uses the same physical radius twice. The initial setting is 1 mm and the range is 0.01–100 mm.

## Opening

Erode first, then dilate the surviving parts. A thin bridge may break and an isolated object without a surviving core cannot return. Increasing radius removes wider protrusions. The final count can fall even when the main outline looks similar.

![Figure 86. Original and Opening. The thin spur and small islands disappear. The result has 7,045 voxels or 14.090 mL.](../assets/manual/opening.png)

## Closing

Dilate first, then erode. Opposing surfaces can meet across a narrow gap. This can repair a notch or join distinct structures. Increasing radius can close a wider space. Inspect the join in neighbouring slices before keeping it.

![Figure 87. Original and Closing. The result has 7,987 voxels or 15.974 mL. Some concavities are reduced.](../assets/manual/closing.png)

Both methods act on centres with the selected plane or volume spacing. A gap across 2 mm slices behaves differently from one across 1 mm columns. If a fine branch matters, undo and try a smaller radius or [filter separated pieces](filterpieces.md). Reversing the sequence cannot reconstruct the original.
