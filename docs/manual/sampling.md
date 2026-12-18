# 13.1   Read a single sample

## Start with a known point

Open **Signal.nii.gz** as **Image**, choose **Ax**, image **33/65**, and set **Slab** to **Off**. Place the pointer near the centre of the brighter spot. Move until the bottom status bar reads **Row 122, Col 60**. Expect the value **8**. Move one column and watch it change.

In **Measure**, toggle **Show / hide values beside the cursor** to bring the readout next to the pointer. The status bar remains available. Check the cell number, especially after moving across a divider. Where geometry is available the status text's tooltip includes the point in LPS millimetres. This case uses −61, +21, 0 mm.

## Reconcile the numbers

| Display or file | Meaning at the peak |
| --- | --- |
| Image 33, Row 122, Col 60 | Viewer numbers start at one. Rows increase down the unrotated axial display. |
| Column 59, row 121, slice 32 | Zero-based array indices in Reference.json. Subtract one and check axis order. |
| RAS +61, −21, 0 mm | The same point with right and anterior positive. In LPS the first two signs reverse. |

The pointer selects the nearest sample centre in the current plane. Magnification lets you aim more precisely. An oblique or fusion sample may already be interpolated. A projection readout refers to the projected value. Its location uses the centre plane. An unavailable or nonfinite value must not be interpreted as zero.

## Keep a permanent observation

The readout is transient. This palette has no independent point-value marker or three-point angle measurement. To record a site, place a text annotation or arrow and document the plane, row, column, value and unit. For a regional estimate use a small ROI and include its pixel count.

[Physical ruler](rulerlab.md) · [Name a measurement](edit.md) · [Compute a mean](square.md)
