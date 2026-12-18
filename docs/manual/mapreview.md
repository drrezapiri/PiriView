# 70.2   Verify a reconstructed iodine map

Use a separate scalar DICOM series or a numerical NIfTI volume. A colour screenshot cannot supply the source concentrations. For practice, use **Pulmonary/Signal** with **Thoracic**. Signal has arbitrary values.

1. Open both images. Check the series names, dimensions, coverage and orientation. Confirm that the background is the intended CT and the overlay is the map.
2. With the slab off, sample a point well inside a uniform region on the original map. Record the position, source value and documented units. Repeat at a second point with a different value.
3. Compare the same physical points with the source workstation. If both values differ by a factor, check the stored transform and units. A fixed difference suggests an offset. Check registration and sampling before interpreting either pattern.
4. Inspect the fusion across several slices. Review the mask and valid region. Select the cutoff in the decoded overlay units. Save the settings and source identifiers with the result.

## If an older project cannot open

A project that needs an unsupported private source cannot open as a partial workspace. Keep it intact. Use a compatible version to export the individual images and masks. Preserve the original project for measurements and links. Verify values and spatial correspondence in a new project before reusing a result. An exported image already contains its recorded samples.

[Check the import](singlemap.md) · [Test a change of scale](tenfold.md)
