# 141.3   Control connected regions and morphology

| Operation | Setting and effect |
|---|---|
| Keep largest connected component | Retain one face-connected region per selected class. A raster-order tie break resolves equal sizes. |
| Keep largest N connected components | **Number to retain** defaults to 2, range 1–128. Higher N preserves more separate regions. |
| Remove small components | **Minimum component volume** defaults to 0.2 mL, range 0.000001–1,000 mL. Requires 3D physical geometry. |
| Fill holes | Fill enclosed background over the declared extent. Inspect real cavities afterward. |
| Binary opening / Binary closing | Erode then dilate to remove narrow connections, or dilate then erode to close small gaps. |
| Advanced operations | Erosion shrinks and Dilation expands. Voxel-count removal defaults to 10, range 1–134,217,728. A fixed count changes physical meaning across grids. |

Radius defaults to 1 mm and accepts 0.001–100 mm. Larger radii reach farther and can cost more memory and computation. Distances use physical spacing with background outside. Face connectivity means four neighbors in 2D and six in 3D. At 1 × 1 × 2 mm, 0.2 mL is 200 mm³ or 100 voxels. Different spacing changes that count.

[Design a deterministic cleanup recipe](aipost.md) · [Order operations and read paired results](aipostcompare.md)
