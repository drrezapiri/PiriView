# 23.1   Import integer labels on the right grid

Choose **File → Open** and add the source and each mask. Set the image role first. Set each mask to **Segmentation only** and choose its reference. Multiple mask rows can point to one image. For an existing source use **Add** and select the already-open image. Review **Associate with images…** separately for any other memberships.

| Volume format | What to check |
|---|---|
| NIfTI-1/2, .nii or .nii.gz and paired header/data | Keep header scaling, affine and matching _labels.json. RAS+ is converted to internal LPS. |
| Analyze .hdr/.img | Check header-derived coordinates carefully. Pairing files does not establish a registered frame. |
| NRRD .nrrd/.nhdr | Keep detached data. Check spatial units. Single-layer Slicer metadata can supply names and colours. |
| MetaImage .mha/.mhd | Keep the raw companion when detached. Review the millimetre assumption. |
| FreeSurfer .mgh/.mgz | Inspect component and affine. Choose the integer labelmap explicitly. |

Use an integer-valued spatial volume. A screenshot, probability channel or colour image is unsuitable as a multiclass map. Do not expect DICOM SEG, RTSTRUCT or overlapping layered mask exchange through this route. Review each split component of a multidimensional input.

Check background zero, label values, orientation, spacing, origin and overlap on several planes. The display can sample a reviewed map by nearest neighbour while its original grid remains intact. A one-voxel boundary can change on a coarser display. If remote or reversed, cancel. Use **Independent segmentation view** for inspection where available. Fix the source or relationship before editing.

[Reference and membership](associations.md) · [Full import review](formats.md) · [Export](writeout.md)
