# 9.3   Choose a file format and component

Use **Add files…** for selected objects and **Add folder…** for recursive discovery. Keep detached companions in their original relative locations. Extract ZIPs first. Inspect the notices below the list and the selected component before choosing its role.

| Input | What to keep and verify |
| --- | --- |
| DICOM | Classic and enhanced greyscale objects, including multiframe. Try .dcm, .dicom, .ima or an extensionless original. Compressed decoding depends on the transfer syntax and available decoder. Study/Second uses lossless RLE. |
| NIfTI-1 and NIfTI-2 | .nii or .nii.gz, or .hdr with .img including gzip pairs. Check header scaling, transform and units. RAS+ coordinates become LPS. Metres and microns convert to millimetres. |
| Analyze | Keep .hdr and .img. Confirm header-derived coordinates independently before attaching a mask. |
| NRRD | .nrrd or .nhdr with data. Verify space and units, especially when missing. Single-layer label names and colours can carry over. |
| MetaImage | .mha or .mhd plus its data. Confirm the millimetre assumption. |
| FreeSurfer | .mgh or .mgz. Check the affine, the mapping from array indices into physical space. |
| PNG, JPEG, BMP, TIFF, GIF, WebP | Frames appear separately. Transparency is composited on black. No patient spacing is inferred. RGB has no scalar ROI intensity. |

## More rows than expected

Real scalar NIfTI inputs with 2–5 dimensions can produce up to 256 components. Separable time or vector components in NRRD and MetaImage may also appear separately. Pick the intended channel or time point. Use **Ignore** for the others. Never count them as extra depth.

For failed compressed input, keep the original and request a compatible, lossless export with geometry and scaling intact. Compare counts and sample values. A renamed extension or screen image cannot repair the source.

[Handle a failed import](matching.md) · [Open the study](study.md)
