# 23.3   Export several images and masks

Choose **File → Export images and segmentations…**. Expand each series. Select **Export image NIfTI** and the individual masks you want. **All**, **Images only**, **Segmentations only** and **Clear** provide starting selections. A shared mask appears once. Review the listed memberships. Batch export selects whole checkpoint cases.

![Figure 98. One scalar image and two independent masks. The selected counts refer to maps, regardless of how many labels each contains.](../assets/manual/exporttree.png)

Choose **New export folder**. With names off, look in case_001 for case_manifest.json, images/image_001.nii.gz and segmentations/segmentation_001.nii.gz with its _labels.json. **Also export one binary mask per label** adds files such as segmentation_001_label_3.nii.gz and companions. Only populated directories appear.

**Include names** uses descriptions, mask titles and label names. Unsafe characters are replaced, unusable stems fall back to numbered names and duplicate stems get suffixes such as _2. Off uses generic display names too. Manifests may still contain identifiers, source relationships and provenance. Review all outputs before sharing.

Each image and mask keeps its own geometry. A fusion has no scalar image checkbox. A missing selected original can block export. Restore it or explicitly omit that output. Omitted references can remain in metadata without a file.

[Reimport a mask](roundmask.md) · [Check metadata](readmask.md)
