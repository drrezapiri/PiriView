# 131.3   Compare the native and learning grids

The file axes, display orientation and tensor axes can differ. A 40 × 40 × 24 file can appear as 24 slices of 40 rows by 40 columns. Compare physical positions using origin, direction and step vectors. A visual left-right match alone is insufficient.

1. Check the intended image and mask overlay in three planes. Inspect matched landmarks at both ends of the volume. Review [geometry and quality control](blockqc.md).
2. Confirm regular scalar geometry, finite intensities and equivalent native grids for every input and reference. The preparation code compares array shapes and affine entries with absolute tolerance 0.00001.
3. Inspect the intensity interpretation. Confirmed CT, a relative signal and an iodine map have different meanings. Avoid turning a display window into a numerical input filter.

**After conversion.** The framework can crop unused margins, reorder axes and resample toward planned spacing. Continuous images and discrete targets need different interpolation rules. A label value is a class, never an intermediate shade.

For a z-score, z = (x − μ) / σ. With μ = 50 and σ = 20, x = 80 gives 1.5. This example explains the scaling. The installed plan determines the actual statistics and mask policy. Do not normalize the NIfTI manually and then repeat the transformation unaware.

[Read an engine dataset by example](airaw.md) · [Separate development and independent testing](aisplit.md)
