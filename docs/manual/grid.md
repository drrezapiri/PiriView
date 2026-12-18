# 11.2   Understand a reconstructed image

Think of each voxel as a sample at a known physical point. The origin positions the grid. The directions tell you which way each axis runs. Spacing tells you the distance between adjacent centres. A section is a grid of points through that volume.

![Figure 35. Clear the shared point from Crosshair settings. Locator visibility is controlled separately.](../assets/manual/cross.png)

## Predict the dimensions

Thorax has 241 columns, 201 rows and 65 slices. The first two spacings are 1 mm and the last is 2 mm. These figures apply to the unrotated practice image.

| Section | Displayed grid | Physical sample spacing |
| --- | --- | --- |
| Axial · Ax | 241 × 201 | 1 × 1 mm |
| Coronal · Cor | 241 × 65 | 1 × 2 mm |
| Sagittal · Sag | 201 × 65 | 1 × 2 mm |

The side views can look blockier because they use the original slice spacing. Zoom changes screen size. It cannot recover missing detail. In a tilted source, follow the direction markers before assigning anatomical meaning to a view name.

## Which numbers are new?

An orthogonal section of this case rearranges the grid samples. Oblique planes and displaced fusion overlays often pass between source centres. Trilinear interpolation combines up to eight neighbours according to the point's location. It can reduce a narrow peak. It cannot supply observations outside the original coverage.

Labels are categories. PiriView uses nearest-neighbour sampling for a corresponding label instead of averaging label numbers. The visible edge can move by part of a voxel. Compare in the original thin section before editing.

> **Check**   If Cor or Sag is unavailable, inspect **Series details…** for irregular spacing, missing positions, inconsistent directions or shear. A two-dimensional raster has no third axis. An independent mask needs a usable orthogonal grid. Obtain a coherent spatial volume rather than inventing spacing.

[Measure on a plane](planeuse.md) · [Check file geometry](headers.md)
