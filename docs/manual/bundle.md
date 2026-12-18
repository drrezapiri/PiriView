# 22.3   Use and export a derived series

For a supported fusion select the fused series and a mask attached to its reference. Both numerical layers are masked, each on its native geometry using the reviewed relationship. Cropped shapes can differ. The displayed blend is never the quantitative input. Inspect corresponding landmarks and finite coverage in both sources. In Lung Perfusion the masking step can load the derived views for subsequent analysis.

Use the derived series and its copied labels in the viewer, Measurements or Statistics. A supported 3D display must handle excluded positions and use the correct scalar source. A narrow finite range can need window adjustment. Check the original slices if rendering is unavailable. A missing 3D image cannot establish an empty mask.

## Preserve both versions

1. After Create choose **Export result…**. Standard export writes a ZIP with numerical images, copied segmentation and manifest. Check whether the dialog identifies the current copy or the creation fallback.
2. Choose **Advanced export** for explicit validity NIfTI maps or an **Unpacked folder**. Select **Save** and a new destination. Review provenance for identifiers.
3. Save the complete project with a new name. Reopen it and check the result, original series, crop and exclusions. Retain all referenced data.

![Figure 96. The export dialog distinguishes the current edited segmentation from the creation mask recorded in the manifest.](../assets/manual/advancedmask.png)

> **Stop before removing a series**   Read the dependency summary. Related fusions and orphaned masks can be removed. Shared masks need a valid remaining reference. Cancel if a needed result is listed. Keep the original data and verified export before changing the workspace.

[Check a reopened project](returnlab.md) · [Inspect alignment](matching.md)
