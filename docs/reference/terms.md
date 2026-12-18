# Viewer and quantitative terms

## Comparing positions

**Frame of reference**   The coordinate system used to locate images. A study can contain several frames. Check the relationship before transferring positions.

**Affine**   A mapping from array coordinates into physical space. It can include origin, scaling, rotation and shear. A rigid alignment uses only rotation and translation.

**MPR**   Multiplanar reconstruction displays sections through a volume. An oblique section cuts at a different angle to the original axes. The pivot is the shared point about which the planning planes turn.

**Slab**   A thickness of parallel samples collapsed onto one image. MIP keeps the highest intensity at each position. MinIP keeps the lowest. An average gives the mean over the sampled depth.

**Fusion**   A display combining a fixed reference and an overlay. Opacity controls the colour contribution. A curtain limits it to part of the display. Registration establishes corresponding positions and resampling evaluates values on a chosen grid.

## Reporting numbers

**HU**   Hounsfield units for appropriately calibrated CT values. A window preset alone provides no calibration.

**Bq/mL and SUVbw**   Activity concentration and uptake normalized by body weight. Converting between them requires verified acquisition and administration information.

**ROI**   A region of interest measured on a plane. Magnetic ROI follows edges between anchors. Smart ROI grows from one or more seed points. Neither automatically labels an entire volume.

**Finite count**   The number of included scalar samples that have usable numerical values. A covered pixel can be missing a sample in one layer.

**Population SD**   Standard deviation computed with the number of usable values as denominator for the variance. **Tolerance** is a permitted difference from the seed neighbourhood mean.

[Basic terms](glossary.md) · [Check the calculations](../manual/arithmetic.md)
