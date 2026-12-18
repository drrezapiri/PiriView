# 35.5   Film the cleaned defect label

**Film 5 · Establish which result was rendered.** Use Stage/Chest, Flow and Pair after [Cleanup](postscene.md). Confirm the generated Lung perfusion and new POST PROCESS result are both present.

1. Close any previous 3D window. Under **3D render → Source** select the new POST PROCESS map. Click **Open selected in 3D**. Check **Perfusion defect** and clear **Normal perfusion**.
2. Hide CT, fusion, heatmap and the cut face. Clear Clip all layers. Use Off smoothing, 0% reduction and full opacity. Choose Anterior. Leave room around both targets.
3. In **Animation** select Clockwise, 4.0 s, 15 fps and Current window. Preview and pause. Recheck Anterior, then choose **Save rotation video** and save Cleanup.mp4.

![Figure 149. Frames 0, 30 and 59. The larger component stays higher than the smaller one. Both exchange sides during the orbit.](../assets/manual/z-film5.png)

**Check.** The 60 frames represent the 19,722-voxel class. The small satellites visible in the original result should be gone. A view along the line joining two components can conceal one behind the other.

If four pieces remain, check the selected map and package result in [Statistics](postcheck.md). If a temporary input fails, return to the original project and [check the snapshot](startfail.md). Never paint over missing scalar samples to make the video work.

[Review the exported file](playback.md)
