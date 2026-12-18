# 53.3   Export the supported results

**Exercise 24 · Verify an exchange file.** Start with the saved Aorta case. Keep the project. Select Lumen under AortaMask in the Segmentation palette.

1. Open **Export segmentation… → Complete multiclass labelmap…**. Choose **NIfTI labelmap** and write **Again.nii.gz** in a new folder. Keep its JSON sidecar.
2. Open Aorta.nii.gz with Again as **Segmentation only** in a separate practice case. Inspect the waist, side branches, grid and label. The exported test preserved the affine and all 73,993 foreground voxels.
3. Return to the saved project for paths and measurements. For a surface illustration open [3D](vascular3d.md) and follow [PNG export](png.md).

![Figure 199. Completed mask export. The file contains native segmentation data independently of the visible section.](../assets/manual/v-write.png)

| Output | What the recipient gets |
| --- | --- |
| Image and segmentation pair | Image grid and label data. No path, CPR, saved section or measurement history. |
| NIfTI or NRRD mask | Native labels with metadata as supported. No source pixels or path. |
| Statistics export | Selected general results, according to the analysis. No vascular path or profile. |
| 3D PNG or MP4 | Rendered pixels. No editable annotations. |

There is no dedicated path CSV, CPR image writer, profile table export or vascular report command. Record stations and readings separately with the saved project. The supplied Routes.csv is synthetic ground truth.

[Image pairs](exportgroup.md) · [Statistics](resultswindow.md) · [Reimport](roundmask.md)
