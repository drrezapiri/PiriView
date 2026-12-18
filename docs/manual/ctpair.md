# 12.6   Overlay a second CT

**Alternative exercise · CT with CT.** Return to the saved Study session with Practice base and Practice second. Keep them separate from the NIfTI exercise. Both are CT, so the order matters. Open **Fusion settings → Create fused image…**.

![Figure 44. The first CT defines the output grid and the second supplies the overlay. Use distinct names for repeated comparisons.](../assets/manual/ctct.png)

1. Set **CT reference** to **1 · Practice base** and **Fused overlay** to **2 · Practice second**. Use **Scalar / material · sequential**. Set **Min** 0 and **Max** 800, then **Apply**.
2. Compare the outer boundary, rings and foci in three planes. Both series share a frame in this test. Only the signal is deliberately different. Leave the transform unchanged.

![Figure 45. A wider overlay range preserves contrast in the brighter focus. The dark tint comes from finite values at the lower end.](../assets/manual/ctct-view.png)

3. Accept the reviewed alignment, choose **Add fused series** and display the result. Inspect image 13. For **Confirm or adjust the pair alignment**, return to the review checkbox. Never enter an artificial shift to enable saving.

[PET with CT](petpair.md) · [Undo or edit](paircare.md)
