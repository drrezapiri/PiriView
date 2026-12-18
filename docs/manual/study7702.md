# 77.2   Predict which image will be suggested

**First check declarations.** Beside a mask, the matching code reads its stem plus .json or _labels.json. SourceImage and Sources constrain paths. SourceSeriesInstanceUID constrains series. When supplied together both must match. Invalid or unavailable declarations prevent guessing. A declaration is evidence, never a request to fetch an external file.

Otherwise compare the mask filename with the image filename or DICOM description. Remove a terminal .gz and the remaining extension, fold case and extract ordered runs of a–z and 0–9. Drop these tokens only.

| Kind | Ignored tokens |
|---|---|
| Modality | ct, pet, pt, mr, mri |
| Image | image, images, img, volume |
| Mask | mask, masks, seg, segmentation, segmentations, label, labels |
| Role | multiclass, multilabel, binary, reference, ref |

The remaining sequences must match exactly and contain a token. Geometry screens the candidates. One plausible match gives a suggestion for review. Several require selection. No images gives an independent view. The chooser also permits an explicit independent reference.

**Example.** CASE_007_CT.nii.gz and case-007-mask.nii share case and 007. Case_7, Case007 and Case_007_0000 differ. Signal and Prediction survive token removal. Select Signal manually in this course.

[Preview the association](study7803.md) · [Group by subject](study7704.md)
