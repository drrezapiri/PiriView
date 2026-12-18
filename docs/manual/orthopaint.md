# 51.2   Edit a mask on a vessel section

Vascular uses the shared Segmentation palette. For a new working mask select the original volume, choose **New segmentation** and **New label**, then verify **Associated series…**. For repairs choose an unlocked existing child. Switch back to a displayed orthogonal section of that source.

1. Let reconstruction finish. Enlarge the field so a test stroke and its surroundings are visible. Select **Manual → Brush** and place a short stroke. Release to commit. Use **Eraser** or segmentation Undo to remove the test.
2. Verify the effect on adjacent original slices. A stroke on a tilted physical plane can change several native slices. A recalled historical plane can also be editable. Verify its position first.
3. For assisted editing verify whether the effect targets a 2D plane, original slices or the 3D source. Check preview and commit explicitly. Finish or cancel pending painting and magnetic contours before moving the section.

A CPR strip is a sampling surface. Its label overlay cannot be painted directly. Use an original or current orthogonal cell. A change of workspace can cancel an unfinished gesture.

**Elements** manages connected pieces of the source segmentation. Reassigning a piece, combining masks and postprocessing change segmentation data. Check any linked path and recompute its profile afterwards. A masked volume is a separate image result and does not transfer path ownership.

[Eraser test](brushv.md) · [Drawing](trace.md) · [Guided contours](keys.md) · [Elements](transfer.md) · [Cleanup](processing.md) · [Masked images](masklab.md) · [Statistics](runstats.md)
