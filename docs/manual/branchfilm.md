# 35.1   Rotate a single segmentation

**Film 1 · Make motion easy to verify.** Start in [Stage/Gradient and Shells](firstscene.md). A sphere can look stationary as it rotates. The unequal arms of Branch make a more reliable test.

1. In **Segments** leave only Branch checked. Use Smoothing Off, Reduce triangles 0%, both surface opacities 100%. Clear both cut switches. Hide CT and fused volumes. Set Heatmap Source to Off.
2. Choose **Camera → Anterior**. Leave a margin above the fork. In **Animation** set Clockwise, 4.0 s, 15 fps and Current window. Start rotation to check the clearance, pause and restore Anterior.
3. Click **Save rotation video** and save Branch.mp4. Wait for the saved message. Play it from beginning to end.

![Figure 145. Branch at frames 0, 30 and 59. Follow the short side arm and the direction cube. The last frame nearly returns to the start.](../assets/manual/z-film1.png)

**Check.** The reference render area was 840 × 620. Current window follows your canvas, so the dimensions may differ. Expect 60 frames and one turn. The lower arm switches sides halfway through. The camera should return after export.

If the arm stays still, check that you opened the new file and that the geometry is visible throughout. If a tip clips, zoom out and save under a new name. [Inspect playback](playback.md) · [Add colours](colourfilm.md)
