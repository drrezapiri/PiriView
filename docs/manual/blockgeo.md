# 111.3   Separate shape from signal

Choose **Geometry** for a spatial question. Request the orientation-specific length, its perpendicular width and the corresponding slice together. Review the winning slice in that case’s mask. See [plane measurements](dimensions.md) for the construction.

![Figure 374. The lower part of Geometry includes whole-region shape measures and physical centroid coordinates.](../assets/manual/b-geometry.png)

## Check the surface by hand

A is a 10 × 8 × 8 mm box. Its exposed voxel faces have total area 2 × (10 × 8 + 10 × 8 + 8 × 8) = 448 mm². The surface-to-volume ratio is 448 / 640 = 0.7 per mm. This is a grid surface, sensitive to small holes and stair steps.

Use [sphericity and centroid](surfacearea.md) for compactness and physical position. Read X, Y and Z in LPS coordinates using the saved transform. Oriented-box axes describe enclosing dimensions. Maximum 3D diameter describes a span. Neither is the largest axial cross-section by definition.

> A and TestA have equal size and shape. To detect their displacement inspect centroids or [compare the masks](blockpair.md).

[Check the tails and spread of the signal](blockdist.md) · [Record the histogram once per run](blockbins.md)
