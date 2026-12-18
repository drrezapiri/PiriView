# 3D glossary and exercise map

**Mask and mesh.** A mask holds voxel membership. A mesh approximates its boundary using triangles. A vertex is a corner shared by triangles. Smoothing moves vertices. Decimation reduces triangle count.

**Ray and projection.** A ray follows one viewing direction through the volume. Composite accumulates colour and opacity. MIP chooses the highest sample and MinIP the lowest. Parallel projection keeps viewing rays parallel.

**Transfer function.** A rule that maps a scalar to colour or opacity. A legend shows colour against a numerical scale. Opacity acts along the ray. A texel is a sample in a display texture, which can represent a whole block of original voxels.

**Face, clip and crop.** A face displays a section. A clip removes a half-space from view. A crop box confines certain volume layers to native image bounds. These controls do not edit the source.

**Focus and orbit.** The camera aims at a focal point. An orbit moves the camera around that centre. Frame rate is the number of pictures shown per second. MP4 is the file container and H.264 is the video encoding.

## Practice routes

- Stage/Gradient with Shells supports [first use](../manual/firstscene.md), [transparent objects](../manual/nested.md), [known intensities](../manual/spectrum.md) and [films 1–4 and 6](../manual/branchfilm.md).
- Stage/Chest and Flow with Pair supports [CT and fusion](../manual/chest.md), [masked results](../manual/paired.md) and [film 5](../manual/resultfilm.md).
- Lab/Field with Truth supports [cavity repair](../manual/cavity.md) and [measurement checks](../manual/unchanged.md).

The Stage/Checks.json file records grids and counts. Use SHA256SUMS_3D for the corresponding subset and STAGE.txt for regeneration instructions. [Glossary](glossary.md) · [Gestures](controls3d.md)
