# 144.4   Resolve a format mismatch honestly

**External adapter boundary.** Check these points before transferring a large folder.

| Requirement | Common incompatibility |
|---|---|
| One CT channel, NIfTI, SimpleITKIO | Two modalities, unspecified channel identity or another transport. Changing a suffix does not convert an image. |
| Contiguous integer classes with background 0 | Regions, ignore targets, arbitrary gaps or a custom label manager. The names come from metadata. |
| Stock supported trainer and DefaultPreprocessor | A custom Python module, unknown normalization or unsupported resampling. |
| Supported PlainConvUNet or ResidualEncoderUNet | Arbitrary imported architecture or required code extensions. |
| Standalone 2d, 3d_lowres or 3d_fullres | Cascades, inherited plans and missing configuration definitions. |
| Explicit compatible fold artifacts | Different plans, incompatible mirroring axes or a checkpoint that belongs to another fold. |

There is no general channel-remapping or class-conversion wizard in this route. Request a compatible export and precise source information. Registration, checksums, model loading and independent scientific evaluation answer separate questions. For the authored package format see [the builder](aibuilder.md).

[Select configurations and checkpoints](aiexpick.md) · [Describe a package without running it](aibuilder.md)
