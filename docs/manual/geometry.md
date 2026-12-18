# 3.3   Recognize a wrong reference

A labelmap assigns whole numbers to voxels. Zero is background. PiriView uses the physical location of each voxel to position the mask. Matching array sizes alone cannot establish correspondence.

## Deliberately incompatible example

Use a fresh session or save your work first. This is a rejection exercise. Do not commit the result.

1. In **File → Open…**, add only Thorax and `Offset.nii.gz`. Set Offset to **Segmentation only**. Choose Thorax as reference.
2. Inspect **Matching / review**. The offset example requires a geometry review. The extra button is a warning to investigate the sources.
3. Cancel the import. Reopen with **Regions** instead. Never force a flip, reinterpret an origin or choose a convenient-looking match to dismiss a warning.

![Figure 7. The Offset row requests review even though its array dimensions match Thorax.](../assets/manual/mismatch.png)

## What went wrong?

Both masks contain identical label numbers in identical array positions. Offset has an origin shifted by **400 mm** along the NIfTI right axis. The entire image is only about 241 mm wide. Their physical extents are disjoint. The normal preparation path rejects this pairing.

Some correctly positioned masks have different spacing. When appropriate, nearest-neighbour sampling selects the nearest label in physical space. This preserves discrete numbers but can change the visible boundary. It cannot register unrelated images.

> **Stop**   If the reference is uncertain, return to the original export and check its source, orientation, spacing and origin. An independent segmentation view can display a mask by itself. That does not verify its alignment.

[Return to import](import.md) · [Review the correct overlay](preview.md)
