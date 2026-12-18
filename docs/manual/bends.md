# 42.1   Compare the same anchors before and after

**Exercise 8 · Isolate the effect of interpolation.** Open Tortuous.nii.gz, Cor 65. Begin at Ax 9 and end at 201. On each twelfth image Ctrl+click the centre of the channel. The 17 levels are 6 mm apart. Finish the route.

1. Keep the original polyline. Record **Measurements → Path length**. Inspect the chords around each bend.
2. Select **Pathlines → Smooth Path** and repeat. Compare the path to the vessel walls at the four outer turns.
3. Choose **Original polyline** to compare. For a second experiment use a new nine-point route at every 24th image and repeat. Inspect whether straight shortcuts cross the wall.

![Figure 168. One set of 17 reference anchors before and after interpolation. Zoom into the bends to see how the line joins the control points.](../assets/manual/v-smoothing.png)

Using exact CSV positions gave 133.070 mm and 134.292 mm. The independent continuous length is 134.632 mm. Our screen-drawn smooth route measured 134.31 mm. **Smooth Path** provides one interpolation rule. There are no minimal, moderate and strong settings. Changing point spacing is a different experiment.

If a bend leaves the vessel, undo and insert an anchor at the missed turn. More interpolated samples cannot recover missing information.

[Interpolation rule](spline.md) · [Check the reconstructed image](bendcheck.md)
