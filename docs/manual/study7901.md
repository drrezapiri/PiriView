# 79.1   Register two channels in one case

**Batch exercise 6 · Create a two-channel project.** Use Case_001_CT, Signal and Reference in a new study. These are simulated images. Save other work before replacing the viewer.

1. In **File → Open…** choose the CT, Signal and Reference volumes. Confirm CT only for the simulated CT. Assign Reference to Signal. Complete the ordinary import review.

2. In [Fusion](fusion.md) choose CT as Background and Signal as Overlay. Confirm matching physical positions and create one fusion. Keep only the two originals and this fusion with the mask.

3. Open Batch Workspace, choose **New…**, name it Two sources and set **Required channels (comma separated)** to ct, signal. Leave target labels blank. Choose **Continue** and save.

4. Choose **Add current workspace…**. Continue with the [binding form](study7902.md).

![Figure 274. Reviewed CT and scalar pair in the normal viewer before registration.](../assets/manual/c-274.png)

**Check.** Two originals, one explicit fusion. Two unrelated loaded images cannot be saved together as a new item. More than two originals are rejected even with named channels. Remove extra series in a separate working copy or register separate items.
