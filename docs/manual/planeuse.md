# 11.6   Measure, preserve and export a view

## Inspect the applied cell

The planner's **Level**, **Width**, **Slab** and **Thickness** let you assess the selected preview. Use the available PET or fusion controls for layered sources. Verify the destination after applying. An existing view of the same source can keep its own display settings. Applying to a different cell can replace its displayed series.

1. Set **Slab** to **Off** in the applied cell. Choose **Measure** and drag the **Distance ruler** between two visible points. The resulting length is a physical distance on that plane.
2. Draw an ROI around a feature and check the source, spacing and units. Scroll away. Select its entry in the measurement list to recall its plane. Confirm the oblique label and slice before editing.
3. If comparing a thick projection, make a **new** ROI on that projection. Record its mode and thickness. Two apparent points on a MIP can come from different depths. The ruler cannot reconstruct their through-plane distance.
4. To paint a segmentation in Standard Viewer, return to **Ax**, **Cor** or **Sag** and set **Slab** to **Off**. Check membership and editing permission. An oblique section can show a mask without allowing a brush stroke.

## Reopen or exchange

Use **File → Save Project As…** to keep the applied stack, cell state and committed measurements. Keep the sources accessible. Reopen using **File → Open Project…** and check the same plane, slice, slab and labels. Save before changing layouts or replacing a source if you need that exact comparison again.

**File → Export images and segmentations…** writes selected source images and masks on their own grids. It does not turn the visible oblique plane, slab projection, window, text or ruler into a new image series. Preserve a project for editable review and record the plane parameters alongside any reported result.

[Physical distance](rulerlab.md) · [ROI arithmetic](arithmetic.md) · [Reopen a project](roundtrip.md)
