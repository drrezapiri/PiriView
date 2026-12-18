# 14.4   Guide a contour along an edge

Use **Magnetic ROI** when a visible boundary is easier to identify than a uniform interior. On Thorax image 33, try the smaller focus on screen right. Use **Slab Off** and zoom until its edge is clear.

1. Select **Measure → Magnetic ROI → ROI guidance settings**. Choose **Source values** for original scalar contrast. **Current window** limits guidance to the display range captured at the first anchor. Set the window before drawing. Changing a colour map alone does not guide the path.

![Figure 53. The default search extends 12 mm beyond the anchor pair. Closer anchors help constrain the path.](../assets/manual/guidance.png)

2. Close settings. Click anchors around the edge in order. For this example try displayed row/column pairs **85/188**, **91/194**, **97/188** and **91/182**. Wait for each path. Backspace removes the last anchor.
3. Choose **Close Magnetic contour for review** or press **Enter**. Inspect the closing edge. Choose **Apply reviewed ROI** or press **Enter** again. Escape cancels the draft.
4. Select the result and toggle **Edit Magnetic / Smart contour points**. Drag a handle, release and check the new label. Toggle off to hide handles. Undo an unwanted edit.

![Figure 54. The proposed contour on the left is still temporary. After applying, the point editor exposes handles on the right.](../assets/manual/magnet.png)

**Edge attraction** (0–100) favours stronger boundaries as it rises. **Smoothing** (0–10 mm) suppresses fine texture in the guide. **Search margin** (1–100 mm) allows detours. For a jump to a nearby edge, cancel and retry with closer anchors or a smaller margin. Use the reset arrow to restore guidance defaults.

[Use intensity instead](smart.md) · [Edit a saved result](edit.md)
