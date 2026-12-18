# 72.2   Reveal an internal low region

**Continue exercise 22** on the processed map. Keep an anterior view and both numerical volumes hidden.

1. Under **Segments** uncheck red and show Normal perfusion at 100%. A closed surface can hide internal regions. Check red again, select Normal perfusion in **Segment** and lower **Surface opacity** to 15%. Keep red at 100%.

![Figure 254. Normal alone and both classes together. The larger interior red region lies on the same side as the larger synthetic lung.](../assets/manual/l-both.png)

2. Restore opacity for the section test. Choose **Cut plane → Source → Segmentation labels**, **Base plane → Axial**, **Base slice** 29. Enable **Clip all layers** and **Show cut face**. Orbit towards the opening and use **Flip side** if needed.
3. Compare adjacent positions with 2D, including the small separate focus on the other side. Clear clipping and face before rechecking the whole object.

Both maps use the Thoracic reference grid. In this example the reconstructed centre at file column 21, row 43, slice 28 maps to (−27, 3, 0) mm. A visible surface is a boundary representation. Use label arrays and their affine for the coordinate check.

[Cut controls](faces.md) · [Heatmap and video](lungfilm.md) · [Physical point](pointthree.md)
