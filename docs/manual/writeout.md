# 23.2   Choose the right export

> **Stop before replacing files**   Commit or cancel pending edits. Use a fresh name and folder. Confirming replacement can overwrite the mask and companion outside segmentation Undo.

Select a child row. Open the arrow beside **Export segmentation…**. The first two options write the mask’s native grid. A displayed reformat or fused colour image is never burned into it.

![Figure 97. The menu separates labelmap export from paired training export.](../assets/manual/formatsout.png)

**Complete multiclass labelmap…** preserves integer values. **Selected segment as binary mask…** writes 1 for the selected class and 0 elsewhere. A selected Repair therefore changes from code 3 to foreground 1. Keep the original value mapping.

Choose **NIfTI labelmap** (.nii.gz or .nii) for a RAS+ affine and matching JSON. The storage integer width may change without changing codes. **NRRD labelmap** (.nrrd) uses LPS geometry and embeds label metadata. Another reader may ignore names, colour, locks or visibility.

## Training pairs

**Image + multiclass mask (AI training)…** and **Image + selected binary mask (AI training)…** require matching original grids. In a CT fusion check the CT reference. Enter **Case ID (no patient identifiers)**. Leave **Include segment names** off unless reviewed. Choose a parent for a new case folder.

For case_001 expect case_001_image.nii.gz, case_001_seg.nii.gz, case_001_seg_labels.json and case_001_manifest.json. If the grids differ, preserve independent files via [project export](exportgroup.md). Do not alter headers merely to pass validation.

[Verify a round trip](roundmask.md)
