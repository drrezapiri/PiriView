# 158.2   Choose interactive CPR quality

**Performance/Quality** in Display sets an interactive policy. The CPR view can use a temporary coarser reconstruction during motion. Stop dragging and allow the view to settle before inspecting small details. The stationary reconstruction and measurements use full sampling.

| Option | Interactive behaviour |
|---|---|
| Automatic | Initial setting. Adapts to recent full reconstruction time. Starts at full density and can use strides of 2 or 4 when the smoothed time exceeds 40 or 100 ms respectively. |
| Fast | Stride 4. Fewer temporary samples can make narrow edges appear less distinct during motion. |
| Performance | Stride 3. Intermediate between Fast and Balanced. |
| Balanced | Stride 2. Denser temporary feedback. |
| Quality | Stride 1 with brief grouping of rapid requests. |
| Maximum | Stride 1 with immediate dispatch. A large reconstruction can still take time. |

A stride of 2 samples at intervals of two positions along the affected sampling direction. It does not double native voxel spacing or change a stored distance. These values describe scheduling and sampling, without a frame-rate guarantee. This preference is independent of [3D scene quality](quality3d.md).

**If a vessel looks discontinuous**, stop moving. Compare [orthogonal sections](sectionsv.md) and the original source. Review path position, slab thickness and field of view before changing smoothing or drawing a new path.

[158.1   Set the theme and locator colours](../manual/prefdisplay.md) · [158.3   Control measurement labels and fill](../manual/prefmeasure.md)
