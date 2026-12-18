# 16.4   Close magnetic contour keys

**Goal · Trace a boundary on two planes.** Use Field alone with a new map Edges and label Ball. Select **Semi-automatic → Magnetic contours** on the axial view.

1. On image 15 choose **Draw key**. Click successive points at the top, right, bottom and left edges of the larger round object. Wait for the path between anchors. Use at least three distinct anchors and click the first again or choose **Close key**. Repeat on image 19.
2. Select a saved key in the list or use the previous and next arrows. Choose **Edit key**, drag an anchor and release to save that key edit. **Cancel** abandons an unfinished draft. The bin deletes the selected key, so verify its slice first.

![Figure 66. A closed key on image 19 and its Guidance settings. Both keys exist while the voxel count is still zero.](../assets/manual/keypair.png)

**Guidance settings** controls the boundary search. Increase **Edge attraction** (10 initially, 0–100) to favour stronger edges. Raise **Smoothing** (0.6 mm, 0–10) to suppress noise at the risk of losing fine detail. Increase **Search margin** (12 mm, 1–100) to allow detours. Reduce it or add anchors if the path jumps to another object.

[Fill between the keys](tween.md) · [Distinguish a magnetic ROI](magnetic.md)
