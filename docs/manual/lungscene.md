# 72.1   Open original and processed surfaces

**Lung exercise 22 · Inspect the anatomy in depth.** Return to Pulmonary, Study Signal at 20 with [Study clean](applylung.md) applied once. Check the original and processed names in the case. Use a qualifying desktop OpenGL 3.2 or newer environment.

1. In Standard Viewer choose **3D → Source → Lung perfusion → Open selected in 3D**. Under **Segments** show Perfusion defect only at 100%. Clear clipping and the cut face. Hide volumes and turn Heatmap off. Select **Anterior** and Fit.
2. Save the view with **Save PNG**, close it and repeat with **POST PROCESS 1**. Keep smoothing, reduction and orientation consistent.

![Figure 253. Full-opacity defect surfaces before and after the three steps. Look above and below the larger connected region.](../assets/manual/l-surfaces.png)

3. Compare five components against two. Return to axial 29 and 39 to confirm the positions. The processed volume is larger despite the loss of three islands. If no surface appears, check visibility, Fit and clip state before changing the segmentation.

> Known camera discrepancy. The Left and Right presets can show the opposite letter on the orientation marker. Verify source laterality against the original 2D image and spatial coordinates. Avoid inferring side from a preset name.

[Normal and combined](lunglayers.md) · [3D controls](scene.md) · [Stage check](stageagain.md)
