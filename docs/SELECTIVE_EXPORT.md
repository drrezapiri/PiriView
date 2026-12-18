# Export selected series and segmentations

From the current project, choose **File → Export images and segmentations…**. Expand a series to see **Export image NIfTI** and its associated segmentations. Each checkbox selects one output. A shared segmentation appears once. Its coordinate reference takes precedence when it is an available member. Otherwise the first available associated series contains the row, which lists the other memberships.

All eligible items start checked. Use **Images only** or **Segmentations only** for a starting selection, then toggle individual items. **Clear** disables Export until an item is checked again. The live counts count segmentations, irrespective of the number of labels. A segmentation with no available associated series appears under **Associated series unavailable**. Older project records without an explicit membership list use the coordinate reference as the default association. An explicitly empty list has no members.

Choose a new destination. The existing controls govern inclusion of names and creation of optional binary masks. The default substitutes generic names. Manifests still carry reference and provenance information and may contain identifiers. Each selected segmentation produces a multiclass NIfTI and its label JSON. Optional binaries apply to each label of that selected segmentation. The batch dialog continues to select whole checkpoint cases.

## Output and geometry

Each selected image uses its original scalar values and physical grid. Each selected segmentation uses its own integer grid and stored LPS affine, including when it is cropped or has a different voxel size from its reference. The existing writers convert the affine to NIfTI RAS coordinates and verify the decoded values. Virtual Fusion displays have no scalar image checkbox. Selecting or omitting an image has no effect on its segmentation selection.

The version-1 case manifest records the relative paths written by this export. Each segmentation records its identity, original primary reference ID, source associations and label subsets, shape, LPS affine, label authorship, repair and prediction provenance. The primary reference has a relative file path and `reference_image_exported: true` when included. When omitted, the path is JSON `null` and the flag is `false`. Each association records the equivalent `image` and `image_exported` fields independently. A masks-only export can retain the approved transform between two associated sources by their IDs. Hashes refer to actual emitted artifacts.

The project action captures the original image catalog and committed labelmaps before review. The worker binds selected images to source records using the same hash, fingerprint and restore logic as project saving. It verifies selected sources again before publishing the staged directory. Omitted originals can be offline. A missing or changed selected original stops publication. Lazy DICOM series undergo their regular scalar geometry check on decode. Labelmaps retain their existing storage limits. Export leaves the saved project, source files and editing history intact.

## Folder contents and label metadata

With names off, each case contains only the selected outputs.

| Selection | Contents of `case_001` |
| --- | --- |
| Images only | `case_manifest.json`, `images/image_001.nii.gz` and subsequent images |
| Segmentations only | `case_manifest.json`, `segmentations/segmentation_001.nii.gz`, its `_labels.json` and subsequent selected masks |
| Mixed | `case_manifest.json` and both populated directories |

With **Include names** enabled, filenames come from the current series description, segmentation title and, for binaries, label name. For example, a mixed export of one series, one segmentation and one binary label contains these files under `case_001`.

| Output | Names off | Names on |
| --- | --- | --- |
| Image | `images/image_001.nii.gz` | `images/CT Arterial Phase.nii.gz` |
| Multiclass mask | `segmentations/segmentation_001.nii.gz` | `segmentations/Aorta.nii.gz` |
| Mask sidecar | `segmentations/segmentation_001_labels.json` | `segmentations/Aorta_labels.json` |
| Binary for label 7 | `segmentations/segmentation_001_label_7.nii.gz` | `segmentations/Aorta - Aortic lumen.nii.gz` |
| Binary sidecar | `segmentations/segmentation_001_label_7_labels.json` | `segmentations/Aorta - Aortic lumen_labels.json` |
| Case manifest | `case_manifest.json` | `case_manifest.json` |

The exporter preserves Unicode, removes an existing NIfTI extension and replaces unsafe path characters. Windows device names receive a leading underscore. Stems have a 120-byte UTF-8 limit, and empty or unusable names get a numbered fallback. Case-insensitive duplicates receive `_2`, `_3`, etc., in project order. Multiclass filenames have priority over optional binaries. Metadata retains the full display names, including characters removed from filenames. Association paths and SHA-256 keys use the final filenames. The same rules apply to batch cases.

Keep the NIfTI and its matching UTF-8 `_labels.json` together. With **Include names** checked, the multiclass and binary sidecars carry the segmentation name, label names, label IDs, byte RGB colors, visibility and locks. The multiclass NIfTI keeps the original label values. Each binary contains foreground 1 and its sidecar identifies the original label value. Association subsets in the sidecars always use the original numbering. With names unchecked, exported display names become `Segmentation 1`, `Segment 7`, etc. The format keeps technical identities, authorship and prediction evidence. Treat the manifest as potentially identifying.

PiriView recognizes its version-1 label sidecar during Open/import review. Choose an independent view or review the intended destination image. The display metadata, including declared empty labels, survives project save/reopen. The exported source segmentation ID, reference and memberships describe the original project. An imported file receives its usual file-based identity and reviewed memberships in the destination workspace. Moving a sidecar alone cannot register a mask to a new image. Older label sidecars still supply whatever names and colors they contain. With a missing or unreadable sidecar, choose **Segmentation only** explicitly and review the import notice and generated labels. Other NIfTI viewers may show just the numerical mask.
