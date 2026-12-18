# 36.2   Separate launch and data errors

Try **Open test scene** first. If that fails too, investigate [graphics](graphics.md) before changing any mask. If it opens, close it and try [Branch](firstscene.md) as a small real input. Record the first error and which step produced it.

| Message or prefix | Action |
|---|---|
| Load a segmentation or create a reviewed fused image. | Import a labelmap against its intended reference or finish alignment review. Close any running child. |
| 3D unavailable or Could not start 3D | Check the selected source, writable temporary space, available RAM and the active runtime. Read any appended reason. |
| Missing 3D dependency | Install the three_d extra in the source environment. For a packaged build use its supplied diagnostics and matching distribution. |
| 3D startup timed out. The main viewer remains available. | Retry a small scene. Check working space and driver initialization. Preparation progress and startup are separate phases. |
| 3D stopped (exit …) or 3D closed before initialization | Keep the exact exit code and reason. A driver or native process can stop before it writes a report. Retest locally. |

**Invalid temporary 3D volume** in an older build calls for checking the exact version, parent and derived masks. Close the scene and recreate a fresh snapshot from the project. Test the original and the [postprocessed example](postscene.md) independently.

Current checks distinguish **invalid spatial affine**, **expected a nonempty 3D grid**, **segmentation labelmap requires integers**, **temporary mask contains an undeclared label** and **infinite scalar sample**. Preserve the originals. Check file integrity, dimensions, labels and associations. Excluded scalar NaN is supported. Never replace exclusions with invented zeros.

If reproducible, report synthetic steps and sanitized messages using [support guidance](support.md). Do not upload snapshots.
