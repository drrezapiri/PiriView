# 54.4   Aorta study · archive the evidence

**Exercise 21 · Part 3 of 3.** Continue with the measured Aorta case. Use the original Lumen label throughout.

1. Inspect the 48 mm section against its overlay. If desired, choose **Use Segmentation Contour** to add an independent ROI. Check that the selected region is the waist. Distinguish the new polygon from the live profile.
2. Use **3D → Open selected in 3D**. Clear clipping and the cut face. Compare the surface with the source at the branch levels. Include the orientation cube when saving a PNG.
3. Return to the workspace. Save **Artery.piriview** and reopen it. Verify four paths and both lines, plus the optional contour if made. Use **Export segmentation…** to write the labelmap. Check the reimport separately.

![Figure 203. The segmentation source selected for 3D and its anterior surface. The narrow middle is separate from the branch junctions.](../assets/manual/v-end.png)

Alongside the project, record the original filenames, path order, smoothing, plane positions, angles, label version, window, boundary convention and units. State which values came from a line, a profile or your own calculation. Preserve the originals, exported companion and reference CSV.

If the surface is incomplete, inspect **Clip all layers** and label selection first. If you corrected the mask, reopen the 3D scene, recalculate and save again.

[Orientation warning](vascular3d.md) · [Verify the project](saveartery.md) · [Check the labelmap](exportv.md)
