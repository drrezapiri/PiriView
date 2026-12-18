# 24.2   Select more regions and sources

**Segment(s)** lets you check labels from eligible maps. Each checked label includes all its pieces. To measure just one piece, use [Elements](transfer.md) in a working copy to move it to a new label. There is no separate per-element checklist in Statistics. Check **ROI(s)** for eligible saved regions defined by measurements.

**Compare with (same physical region)** lists compatible sources when available. Choose the originals to compare. A fusion exposes separate numerical components. Check the metric group and units for each. The same label can have different means in two images. Overlapping owners remain separate rows. Adding their volumes can double count space.

![Figure 101. The first result columns identify the region and component before the sample counts. Check coverage before reading the mean.](../assets/manual/rampresults.png)

## Which numbers go in?

The file may store integers with a scale and intercept. PiriView uses decoded numerical samples, including applicable import rescaling, before WL, colour, zoom or opacity. Calibration can then produce a separate quantity.

For a native whole label use its grid positions. Across reviewed grids the physical position maps into the source and scalar samples use linear interpolation. Missing support produces uncovered positions. A nonfinite contributing neighbour may exclude a sample. For a captured plane the categorical mask is sampled by nearest centre on the frozen lattice. Boundary pixel counts can therefore differ from a native section.

An ROI keeps its defining plane or supported slab semantics. A projected value summarizes depth. It cannot provide a whole-label volume. Compare [ROI arithmetic](arithmetic.md) and [sampling counts](counts.md).
