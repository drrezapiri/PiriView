# 39.2   Follow a bend through successive levels

**Exercise 3 · Follow the centre through a turn.** Open Curve.nii.gz as in [Exercise 1](enterartery.md). Use Cor 65 for an overview and Ax for a precise slice. Keep slab off.

1. Start **Pathline Generation → Manual → New Path** in the coronal cell. Place P1 at the lower end of the white channel, level 9 on Ax.
2. In the axial cell visit images 33, 57, 81, 105, 129, 153, 177 and 201 in order. With **Draw Path** active, Ctrl+click the centre once per level. Recheck Cor after the third point.
3. Choose **Finish Path**. Expand **Pathlines → Control points (9)**. Select Point 5 with an original cell active. It should return to the widest excursion, L = 17 mm, S = 0.

![Figure 156. After three points and after nine in the central coronal plane. The direction turns back toward the midline.](../assets/manual/v-bend.png)

The analytical curve is 103.045 mm long. Straight chords skip part of each bend. A dense cluster of imprecise clicks can instead add zigzags. Place extra anchors around changes in direction and inspect from a second plane before smoothing.

If a point disappears as you scroll, return to its level. The source shows only the portion within half a slice step. Check that you stayed on Curve.

[Insert a missing anchor](insertpoint.md) · [Compare smoothing](bends.md)
