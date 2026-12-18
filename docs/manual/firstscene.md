# 26.2   Open your first 3D scene

**3D exercise 1 · Find the branch.** Start in Standard Viewer with a working [3D installation](graphics.md). Save any open project first.

1. Choose **File → Open**. Select Stage/Gradient.nii.gz and Shells.nii.gz. Keep the companion JSON beside Shells. Use **Image** for Gradient and **Segmentation only** for Shells, referenced to Gradient. Leave **Confirm CT modality** clear.
2. Review the geometry and association, tick the review box, choose **Prepare and preview…**, then accept the verified import. Open Gradient. Go to axial image 51. Compare the ring with the [reference slice](stage.md). For matching colours use [Segment color](nested.md).
3. Select the cube **3D** in the tool palette. Under **3D render → Source** choose Shells. Click **Open selected in 3D**. Wait for the separate window.

![Figure 110. The main palette and the initial view. A central cut through the shell is expected with fresh settings. The reader illustrations show controls and render captures separately.](../assets/manual/z-entry.png)

4. In **Cut plane** clear both **Clip all layers** and **Show cut face**. In **Segments** leave only **4: Branch** checked. Choose **Camera → Anterior**. Expect one fork with a lower side arm.

If the list is empty, check that the mask was imported as a segmentation. If only a dome remains, clear Shell and check clipping again. [Turn the branch](orbit.md) · [Startup problems](startfail.md)
