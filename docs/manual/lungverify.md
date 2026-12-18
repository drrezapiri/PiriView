# 74.3   Verify the result outside the viewer

Use **Pulmonary/Checks.json** for the geometry, counts, component numbers and unrounded percentages. Verify the extracted files against **SHA256SUMS_LUNG** in the root. Earlier checksum lists cover earlier subsets. Keep the generator scripts together.

## Independent calculation

1. Read the scaled NIfTI arrays in file axis order. Confirm that Thoracic, Signal and Sides have the same affine. Select codes 1 or 2 in Sides. Intersect with finite Thoracic and finite Signal.
2. Start a zero integer array on that grid. Write 1 where selected and Signal ≤ 20. Write 2 where selected and Signal > 20. Compare every position with Expected and the complete exported original. The expected mismatch count is zero.
3. Count each class. Multiply by the absolute determinant of the affine’s spatial block in mm³ and divide by 1,000 for mL. Verify 7.130 and 153.014 mL. Compare the sum to total classified volume.
4. For a package, start with code 1. Use a physical 2 mm ball, face connectivity and the stated step order. Clip to the valid region after each operation. Assign every other valid position to 2. Compare the entire exported result and geometry.

**lung_case.py** in the ZIP implements the reference with NumPy, SciPy and NiBabel independently of the viewer. Run it beside the earlier generators with a fresh ZIP destination. Its Coarse check interpolates validity separately. Its Partial check slices the original grid. The equal-grid shortcut above is inappropriate for a displaced or resampled layer.

[Check coverage](coverage.md) · [Sequence definitions](orderdelta.md) · [Save a protocol](lungrecord.md)
