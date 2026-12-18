# Large volumetric heatmaps

A heatmap samples selected segmentation voxels from a reviewed scalar image.

## Preparation and display

Automatic picks the finest integer sampling factor that fits the host, graphics and per-axis limits. Original requests the native segmentation lattice. Balanced starts at 2× per axis, Low at 4×. These reduce dense texture storage by approximately 8× and 64× before padding. The control and its reported XYZ texture dimensions and physical spacing are independent of the ray step and camera quality. Existing saved scenes default to Automatic.

Host allowance uses half of available physical memory, with 32 MiB reserved for working space. Each output voxel budgets 12 host bytes and 8 texture bytes including staging. Visible CT/PET inputs and CT used for cropping consume additional capacity. The renderer checks the current OpenGL 3D texture-axis limit. It uses half of NVX-reported free graphics memory where available, or one third of dedicated VRAM on a single identifiable Windows adapter. Unknown graphics memory receives a conservative 384 MiB allowance. The fallback axis bound before context discovery is 2048. These estimates cannot guarantee driver allocations.

The builder scans label planes in bounded tiles. Coincident lattices use direct scalar indexing. Other grids use the reviewed physical mapping and trilinear sampling. Each reduced texel retains the maximum finite selected sample within its native block. Transparent padding and unsupported blocks encode as zero. Valid negative and true-zero samples have distinct supported codes. Thin structures and isolated hotspots contribute even when they occupy a single voxel. Reduced blocks can thicken structures, merge nearby lesions and hide lower-valued samples in the same block. Use Original for native display detail. All numeric analysis, editing, export and AI continue to use the original arrays.

The renderer borrows the derived contiguous grid, prepares surfaces only when visible and uses small placeholders for hidden CT/PET layers. Crop requires CT coordinates. Camera movement, clipping, display range, opacity and colormap updates reuse the numerical grid. A changed source, selection or sampling request is prepared before replacing it. Close 3D from the main viewer to cancel detached processing. The main viewer writes snapshots through its cancellable worker with bounded chunks and rejects child settings from stale source revisions.

## Masked CT and Lung Perfusion results

Masked Volume writes excluded or invalid source coverage as NaN. The detached 3D scene reader accepts NaN in real scalar images, including unused associated images and reviewed Fusion overlays. A completely excluded scalar image has empty coverage. Infinity, unsupported scalar types, malformed grids, invalid affines and undeclared segmentation labels cause a source-specific error. Snapshot labelmaps must contain integers. Scalar and label arrays stay read-only on their native grids.

A solid surface uses the segmentation alone. A visible image cut face draws polygons only for finite, covered pixels. Surface heatmaps retain their established gray appearance where a sampled vertex has no scalar coverage. Volumetric heatmaps retain the selected-label sampling and display-resolution budgets described above.

When a partially covered scalar volume becomes visible, the renderer builds one native-grid float32 display texture. Code 0 marks exclusion. Finite values occupy [1, 2], with a constant finite field at 1. Color and opacity curves take their knots from the original scalar window or preset and map them into this interval. Nearest-neighbor texture sampling preserves the coverage boundary. MinIP skips excluded samples when reducing a ray. CT, Fusion overlays and combined heatmap layers share this mapping. A switch between mappers can reuse the active texture. Original intensities, affines, labelmaps, statistics and perfusion percentages use the source arrays. A volume that exceeds the graphics or host allowance can still be viewed as a segmentation surface with its scalar layers hidden.
