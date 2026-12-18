# 52.1   Inspect the branching surface

Use Aorta.nii.gz with AortaMask.nii.gz. Inspect Cor 65 and Sag 65 first. Confirm the longer lateral branch points toward L and the anterior branch toward A.

1. Open the **3D** palette. Select **AortaMask** under **3D render → Source** and choose **Open selected in 3D**. The scene uses a snapshot of the segmentation and image.
2. In **Cut plane**, clear **Clip all layers** and **Show cut face**. In **Segments** show **Lumen**. Use **Camera → Anterior**, then compare the lateral view with the original sagittal slice.
3. Orbit and lower surface opacity to inspect overlaps. Use **Fit** if the object leaves the frame. Reopen after changing the mask.

![Figure 197. PiriView surface renders with medium smoothing. The near faces show A and L. The lateral view separates the anterior branch from the trunk.](../assets/manual/v-volume.png)

**Laterality check.** The Right preset places the camera on positive LPS X and shows L near the camera. Left shows R. This known discrepancy remains under review. Verify source markers and the cube before labelling any exported view.

The renderer can display labelled surfaces and image-derived colour. It does not import vascular paths, a diameter trace, CPR sheets or moving section markers. Camera motion and the 3D cut plane do not synchronize with the saved orthogonal view.

[Scene setup](firstscene.md) · [Camera](orbit.md) · [Opacity](nested.md) · [Colour](spectrum.md) · [PNG](png.md) · [MP4](writefilm.md)
