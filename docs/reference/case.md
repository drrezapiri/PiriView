# Practice case and quantitative reference

The separate **PiriView_Tutorial_Dataset.zip** contains a synthetic, thorax-inspired case. Its shapes and intensities are teaching aids. They do not model disease or establish clinical units.

| File | Use |
| --- | --- |
| Thorax.nii.gz | Primary scalar image. The centres of two high-contrast rings have value 1200. |
| Regions.nii.gz | Matching labelmap. Label 1 is Large focus and label 2 is Small focus. |
| Offset.nii.gz | Same labels with a 400 mm shift toward the right. Reject this pairing. |
| Signal.nii.gz | Optional second scalar image on the Thorax grid. Its peaks are 8 and 5 in arbitrary units. |
| Reference.json | Dimensions, voxel axes, transforms, landmark positions, signal peaks and counts. |
| SHA256SUMS | Checksums for the original exercise subset. See the [complete file guide](kit.md). |

Keep both `_labels.json` files. Each supplies label names for its own mask. The README and `dataset.py` are optional regeneration resources. No programming is required to use the supplied files.

## Three independent checks

- **Geometry**   The grid contains 241 × 201 × 65 voxels. Its centre has physical coordinates (0, 0, 0) mm. The first stored voxel in RAS coordinates is (120, 100, −64) mm.
- **Length**   The two ring centres have the same row and slice and differ by 60 columns. With 1 mm per column, expect [60 mm](../manual/distance.md).
- **Volume**   Each voxel occupies 1 × 1 × 2 = 2 mm³. In the untouched Regions grid, 2,693 voxels give 5.386 mL for Large focus. The 1,017 voxels of Small focus give 2.034 mL. One mL is 1,000 mm³. These are native counts before editing or resampling.

[DICOM exercises](inputs.md) · [Quick Start](../manual/start.md) · [Study the overlay](../manual/preview.md)
