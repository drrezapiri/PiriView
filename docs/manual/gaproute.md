# 40.6   Reproduce a failed search

Repeat [Exercise 6](maskroute.md) using **Gap.nii.gz** in place of FocalMask. Keep Focal as the image. The source remains continuous but seven label slices are missing at Ax 102–108.

1. Select Gap’s Lumen. Place the same start and end on opposite sides of the break. Choose **Generate Path**.
2. Read **No face-connected route**. Scroll across the gap. A guidance point in the missing region also fails the inside-label check.
3. Cancel the session. Open the complete FocalMask as a separate reference, select its Lumen and repeat. For a correction exercise edit a working copy of Gap on the original slices, verify the repaired component and regenerate.

![Figure 164. The interruption cuts across the narrowest part. The tracker explains why it cannot join the endpoints.](../assets/manual/v-gap.png)

Segmentation-Guided uses six face neighbours and a physical A* cost that penalizes proximity to the boundary. Connectivity is fixed. Corner contact cannot bridge a gap. Five local smoothing passes test adjacent chords for containment while holding constraints fixed. Editable controls are added at roughly 4 mm intervals along the dense route.

Large searches use tiled distance fields and stop at 45 seconds or the 750,000 node or queue budget. Try closer endpoints. There is no separate skeletonization, automatic branch extraction or bridge-gaps switch.

[Repair slices](trace.md) · [Inspect components](islands.md)
