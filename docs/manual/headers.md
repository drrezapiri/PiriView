# 9.2   Read the geometry and values

A study groups an examination. A series identifies a set of related objects. A frame of reference identifies a coordinate system. Inspect all three before comparing acquisitions. One folder can contain several studies. Review each subject separately and exclude unrelated rows.

![Figure 23. The first CT series has 25 images. The representative header describes one object. Scroll down for grid and navigation checks.](../assets/manual/details.png)

## Which slice comes first?

For a classic stack, PiriView uses the physical positions along the normal to the image plane when available. That normal is perpendicular to the row and column directions. Full instance numbers provide a fallback, then file order by path. Ties can also be ordered by path. In Base, file 01 is at +24 mm and file 25 at −24 mm. Do not equate filenames with displayed image numbers.

Spacing is the centre-to-centre distance. Slice thickness can differ. Check the first and last positions, orientation, dimensions and regularity. Repeated positions, mixed directions or missing coordinates can leave native browsing available while preventing reliable reconstruction. Recover the complete consistent series before measuring.

## Read the rescale

Multiply a stored value by the slope and add the intercept. Base stores 2200 at the central bright markers, giving 1200 after subtracting 1000. Enhanced objects can specify separate transforms per frame. Check per-frame information before relying on shared or object-level tags. Absent factors can fall back to 1 and 0. This alone establishes no unit.

> **Privacy**   Right-click an image without dragging for **Copy slice metadata** when available. **Copy report** in Series details can retain descriptions and identifiers even when names are omitted. Inspect locally and clear the clipboard after use.

[Formats and decoding](formats.md) · [Units](calibration.md)
