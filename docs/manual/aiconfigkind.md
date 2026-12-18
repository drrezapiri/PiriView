# 136.2   Compare networks on the same case

| Configuration | Representation and trade-off |
|---|---|
| 3d_fullres | The usual starting point. Uses volumetric patches at planned full resolution. More context through the slice axis can cost additional memory. Full resolution here still allows resampling. |
| 2d | Uses planar patches. Whole-volume mode presents slices from the volume. A 2D patch does not supply the same through-plane context as a 3D patch. |
| 3d_lowres | Coarser volumetric representation when the plan supplies it. Can cover a larger physical field per patch but may lose thin branches. |
| Cascade | A framework cascade would feed an earlier low-resolution prediction into a later fit. Local training defers cascade execution. Choosing two configurations separately does not create that dependency. |

**Choose with a question.** A researcher comparing thin branch boundaries with coarse localization should retain exactly the same subjects and validation assignments for both studies. Clone the experiment, change one setting and preserve separate output roots. Record the generated plan as well as the visible choice.

Configuration discovery depends on the saved task and supported engine. A small shape dataset may give the planner no reason to create a low-resolution variant. If it is absent, do not type a guessed ID into a folder name.

[Select a trainable configuration](aiconfig.md) · [Select specific training planes](aislices.md)
