# 67.3   Remove projections or bridge gaps

**Exercise 17b.** Create one True 3D step per package. Choose **Opening** for the first, **Closing** for the second. Use Radius 2 mm. Apply each independently to the original.

![Figure 231. Each operation contains two passes even though it occupies one row.](../assets/manual/l-shapeset.png)

![Figure 232. Original, Opening, Closing on the same axial section. Look at the narrow extensions on the larger ring.](../assets/manual/l-shape.png)

**Opening** erodes then dilates. A narrow projection lost in the first pass may not return. A thin bridge can break. Here defect volume falls by 1.702 mL to 5.428 mL. A surviving shape can still have multiple pieces.

**Closing** dilates then erodes. Nearby areas can merge and a small gap can disappear. Here defect volume rises by 0.738 mL to 7.868 mL. Check whether a high-valued structure is now enclosed by the low class.

Both use the same physical distance, padding and range as Erode and Dilate. In planar mode a connection through an adjacent slice is invisible. The domain clips the completed operation. Two separate package rows can introduce an intermediate clip and need not reproduce a single compound operation near a mask edge.

If the two views look alike, inspect adjacent planes and compare the numerical counts. [Compare order](orderlung.md) · [Morphology background](order.md)
