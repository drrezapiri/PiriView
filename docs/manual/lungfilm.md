# 72.3   Export a view and a rotation

In the processed scene choose **Heatmap → Source** and select the masked overlay. Use Surface, minimum 0 and maximum 60, Rainbow, and **Show quantitative legend**. Inspect the defect alone. Then enable both labels at full opacity and check the outer surface.

![Figure 255. Oblique cut face, defect surface coloured by the overlay and both classes together. The cut is viewed from below. Grey at the outer boundary does not indicate zero.](../assets/manual/l-map.png)

The surface can straddle excluded space. A required nonfinite neighbour can prevent a value even where the interior is valid. Inspect the masked numerical layer and use [sampling checks](samples3d.md). The artificial negative samples also fall below this display minimum. Do not estimate class fractions from colours.

1. Restore the [two-class transparent view](lunglayers.md). Turn Heatmap off. Choose **Save PNG** and inspect the saved image.
2. Open the rotation controls. Choose current view size, Clockwise, Duration 4 seconds and Frame rate 15. Preview the turn. Choose **Save rotation video** and a fresh .mp4 filename.
3. Verify 60 frames. The demonstration run produced 840 × 620 pixels in the capture window. Your current size can differ. If a clip or face hides the red region, clear both and export again.

A video contains display pixels. Save the label maps too. The example used PiriView’s Linux VTK 9.5.2 software rendering path. Physical graphics hardware and Windows were outside this demonstration.

[PNG metadata](png.md) · [Video timing](timing.md) · [Write MP4](writefilm.md)
