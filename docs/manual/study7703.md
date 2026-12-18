# 77.3   Select by format and by purpose

![Figure 266. The three entry points use the same source review for ordinary images.](../assets/manual/c-266.png)

**Add folder…** scans recursively. Select original files or folders, avoiding symlinks. Folder boundaries do not group images as a patient. A DICOM series may span many files. Review each logical series, reconstruction, frame geometry and modality. The shared [file picker](import.md) lists DICOM (.dcm, .dicom, .ima), NIfTI (.nii, .nii.gz), .hdr/.img pairs including gzip, NRRD (.nrrd, .nhdr), MetaImage (.mha, .mhd), MGH/MGZ and common pictures (PNG, JPEG, BMP, TIFF, GIF, WebP). Keep detached payloads beside their headers. A visible file extension does not guarantee a usable scalar volume, calibrated spacing or a compatible segmentation.

| Arrangement | How to bring it in |
|---|---|
| One image per case | Scan a folder of distinct scalar volumes. Inspect the proposed item for every series. |
| Parallel image and mask folders | Add the image files, then use **Add source folder…** for masks in the same draft. Check every reference before adding. |
| CT and PET, or two reconstructions | Review one intended pair per examination. Configure fusion explicitly or keep them separate. |
| Multiple examinations | Give each visit a distinct token in image and mask filenames. Retain the same group ID where appropriate. |

**Add image + segmentation…** and **Add files…** use the same intake. Training-pair manifests have a dedicated route. A portable Dataset, project file or CSV of paths cannot substitute for a collection of logical image sources. Unsupported or corrupt files may yield no candidate. Check the count before proceeding.

[Manifest route](study7805.md) · [Image-only practice](study7801.md)
