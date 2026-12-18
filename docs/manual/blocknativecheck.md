# 120.3   Test an exported association before reuse

Inspect the first **case_manifest.json** alongside its **images** and **segmentations** folders. Confirm the application version and file checksums. Identify the reference image and all other associated images for each mask. Preserve restrictions on which labels an association covers.

## Round-trip check on the practice copy

1. Open a clean viewer. Use the [grouped export guidance](exportgroup.md) and review the exported image and RefA multiclass mask together. Confirm their intended roles. If names were omitted, use the manifest and integer labels.
2. Check 48 × 40 × 12 samples, spacing 1 × 1 × 2 mm and the physical placement. RefA Block should occupy axial slices 5–8. Measure 320 positions and 640 mm³.
3. Compare a separate binary Block mask with the multiclass foreground for value 1. Do not infer the original class number from a binary file.

An export preserves native grids and loaded scalar values. A saved association or coordinate link can join different grids without resampling. Verify geometry before any downstream pairing. Keep repair, review and prediction provenance. Export does not turn a prediction into a reviewed reference.

> Inspect filenames, label metadata, source identifiers and creator information even when the display-name option was cleared.

[Export native images and masks by case](blocknative.md) · [Decide who can work on a case](blockteam.md)
