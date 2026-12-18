# 33.1   Choose which detail to spend time on

There are three independent sources of detail. A **mesh** has triangles. A **volume** has grid samples and a step between samples along the viewing ray. The **output** has screen or file pixels. Adding more of one cannot undo information lost in another.

![Figure 142. CT in Composite and MIP. Projection controls appear only for a projection. CT quality is separate from the mode and window.](../assets/manual/z-ctpanel.png)

| Task | Starting adjustment |
|---|---|
| Small labels | Start with Smoothing Off and 0% reduction. Check isolated objects before hiding context. |
| Large CT | Use one volume. Interactive takes steps of 1.50 in image index coordinates. Balanced uses 0.75. Use High at 0.35 to inspect fine rays. These are not fixed millimetre distances. |
| Many objects | Check fewer labels. Hiding an actor can leave it cached. Moderate reduction helps complex surfaces. Compare the tips before accepting. |
| Dragging a plane | A live preview can use a 2.0 step and an oblique grid up to 128 across, refining up to 768 on release. Drag updates are grouped roughly every 33 ms. |
| Figure or movie | Wait for the settled view. Compare High against Balanced, then verify the chosen output size with a short clip. |

Mesh extraction, resampling, memory copies and encoding cost CPU time. Volume ray casting uses the graphics context. A software implementation can do that work on the CPU. High quality cannot guarantee interactive playback. [Memory](capacity.md) · [Save a frame](png.md)
