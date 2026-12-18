# 103.5   Bind two original images to one case

Start a separate project before adding cases. Enter **first, second** as Required channels and leave Target labels blank. Choose **Hide** to return to the viewer. Use the [reviewed import](import.md) with **Channels/First**, **Second** and **Target**.

![Figure 346. Check each role against its filename before continuing.](../assets/manual/b-channels.png)

1. Only **First** is a simulated CT phantom. Tick **Confirm CT modality** for First. Import Second as a scalar image and Target as a segmentation on First. In [Fusion](fusion.md) choose First as CT reference and Second as overlay. Inspect all three planes, keep the matching coordinates, confirm alignment and add the fused series.
2. Reopen **File → Batch Workspace…**. Choose **Add current workspace…**. Name the case Channels and enter an optional group ID. Choose **First** for **Template reference image**.
3. Read the image description on each **Channel** line. Bind First to **first** and Second to **second** even if file order differs. Confirm registration. Expand the saved case and inspect its original images and target.
4. For Statistics check both roles and the Block label. Measure the same region on both sources. Verify the source relationship if either channel is unavailable.

## Predict the result

At each location First = SignalA + 400 and Second = 2 × SignalA + 800. The expected Block means are 516.5 and 1,033 if both sources sample the full reference. The second image doubles every value. It does not double the physical volume.

> Two originals require an explicitly configured fusion. For unrelated images use separate cases. Never declare a real source CT for the sole purpose of pairing it.

[Resolve an ambiguous role or displaced grid](blockambiguous.md) · [Review fusion and paired manifests](blockfusion.md)
