# 98.2   Interpret the folder and filenames

Start at **project_manifest.json**. Match the ordered folders case_001, case_002 and so on to the study identifiers in the manifest. Each case_manifest.json records exported contents and file identities. Check the actual paths.

| Location | Typical content |
|---|---|
| images | Original regular scalar grids as .nii.gz. A display fusion does not become an extra scalar image. |
| segmentations | Multiclass maps, accompanying _labels.json files and any requested per-label binaries. |
| Generic names | image_001, segmentation_001 and suffixes such as _label_2 for binary masks. |
| Names included | Sanitized descriptions and segmentation names. Repeated stems can receive _2, _3 and so on. Invalid names can fall back to generic stems. |

The exporter checks the affine and voxel values. Regular image geometry uses column, row and slice steps plus origin. Each segmentation keeps its own physical grid. A binary output uses value 1 for the chosen label. The manifest retains the source label value.

Colour images, irregular grids, invalid transforms and unresolved originals can prevent export. An image-only case may have no segmentations folder. A missing map cannot be recovered by ticking the binary option. Use a fresh destination and retain the manifests when moving the files.

[Reimport an image and masks](study9803.md) · [Resolve missing sources](study9403.md)
