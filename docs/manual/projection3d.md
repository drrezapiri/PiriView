# 29.4   Compare the brightest and darkest rays

**3D exercise 9 · Diagnose a flat projection.** Continue with Stage/Chest, Flow and Pair. Show only Chest at 35%, Anterior. Turn off volumetric heatmaps, the fused volume, crop and clipping.

1. Choose **CT mode → MIP (maximum)**. Set **Projection level** to −200 and **Projection width** to 1800. This maps −1100 to black and 700 to white before opacity. The brightest value along each ray wins.
2. Select **MinIP (minimum)**. The lowest value wins. In this example the surrounding low background makes the result almost black. The cube still responds to rotation.
3. Return to MIP. Change only Width to 4000 at the same level. Watch the contrast compress. Recover with 1800 or change the level to centre your range.

![Figure 124. MIP, MinIP and wide-window MIP. The faint middle image is an actual projection of low samples.](../assets/manual/z-projections.png)

The projection uses grayscale, without composite tissue shading. Width is at least 1. CT opacity still applies. Selecting a CT preset also suggests a projection level and width. Lung uses −600/1500, Soft tissue 50/400 and Bone 500/2000. Recheck both fields after changing preset.

Extrema discard depth. Rotate or [crop](boxcrop.md) to isolate the object. If a mode is disabled, hide the other volume and switch Heatmap to Off or Surface. [Fused projections](fusion3d.md)
