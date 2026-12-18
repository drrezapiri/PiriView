# Quantitative methods at a glance

**First choose the domain.** Record the source series and component, calibration, mask or ROI, spatial relationship and scope. The same label can give a whole-volume number, an area on a captured plane or a set of slice results. A visible overlay is insufficient evidence of quantitative correspondence.

| Question | Definition, worked values and limitations |
|---|---|
| How far or how large? | [Distance and area](methodspace.md) · [Volume and count](../manual/counts.md) · [Bounding axes](../manual/dimensions.md) |
| What values occur? | [Finite sample moments](methodsignal.md) · [Percentiles](../manual/percentiles.md) · [Histogram](../manual/frequency.md) · [Source restriction](../manual/rangefilter.md) |
| Which physical units? | [CT calibration](../manual/calibrated.md) · [PET uptake](../manual/uptake.md) · [Reconstructed maps](../manual/mapreview.md) |
| Do two masks agree? | [Overlap and distances](methodmatch.md) · [Boundary tolerance](../manual/blocktolerance.md) · [Empty structures](../manual/study9301.md) |
| What is the correct denominator? | [Vessel and lung examples](methodregion.md) · [Regional weighting](../manual/sideweight.md) · [Pooled counts](../manual/blockmicro.md) |
| Can I combine cases? | [Per-case summaries](../manual/blockmacro.md) · [Exclusions](../manual/blockexclusions.md) · [Training folds](../manual/airesults.md) |

Keep the unrounded export. A display of 0.00 can mean a small nonzero estimate. A missing value needs its recorded reason. A failed operation supplies no score.
