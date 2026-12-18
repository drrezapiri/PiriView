# Open images and segmentations

## Workflow

1. **File → Open…** (`Ctrl+O`) opens the empty selection window first. Use **Add
   files…** and **Add folder…** repeatedly to collect a mixed batch. Folders are
   recursive. Extensionless DICOM is recognized. Duplicate selections are skipped.
   Additional objects from one DICOM series merge inside this pending batch.
   they never resize a live series. **Remove selected** removes rows. **Clear list**
   empties the draft and its notices. Both leave the live workspace untouched.
2. Choose **Add** or **Replace workspace** in the review window. Add is the default
   when a workspace exists. Replace discards all old series, cached data, fusion
   recipes, pair links, masks, visible/hidden cell state, tool selections and layout
   divider history after successful preparation and confirmation. Application
   preferences (crosshair/locator colors) survive Replace. They are not workspace state.
3. Choose **Image**, **Segmentation only**, or **Ignore** for each candidate. Select
   several rows and use **Set selected role…** to change roles together. Ignore
   keeps a row listed and preserves a mask's reference when temporarily excluded.
   NIfTI and other scalar medical volumes can be images or labelmaps. The filename
   never silently determines the role. Reference suggestions appear after choosing
   Segmentation only. Select a reference or an **Independent segmentation view**.
   Use **Associate with images…** for additional images and per-image label subsets.
   Newly selected images form the default reference list. In Add mode, **Use an
   already-open image…** explicitly opens a separate picker. Previous images are
   not mixed into the default list. Replace excludes them completely.
4. Review any coordinate assumptions and selected associations. Matching accepts
   different grids through nearest-neighbour sampling in physical LPS millimetres.
   It does not register images, infer patient identity, resize by array shape or
   align volume centres. Disjoint physical extents are rejected. The overlay
   preview is the user's final visual check of anatomical correspondence.
5. **Prepare and preview…** decodes every selected source before changing the live
   workspace. Browse the preview's planes and slider, then **Add to workspace**
   or **Replace workspace**. Cancel returns to review. Decode/validation failures
   leave the existing workspace intact. Unwanted files can be explicitly ignored.
6. Double-click a catalog entry to display it. Imported masks appear under
   **Segments** for the selected reference. Each nonzero label keeps its original
   integer identity, name when provided, color and visibility. Label 0 is background.
   Label visibility is shared across that mask's associated images. Per-image
   subsets determine which labels belong to each image.

## Exporting a labelmap

Select a label in **Segment**, then use **Export segmentation…**. A complete export
retains every original integer label. A selected export creates a 0/1 binary mask.
NIfTI converts the internal LPS affine to the format's RAS+ convention and writes a
`_labels.json` companion. NRRD retains LPS geometry and embeds label metadata. Both
write the segmentation owner's committed original `slice,row,column` grid without
resampling or changing the imported source. Finish or cancel a stroke first. Existing
destinations are rejected by the service unless the UI has obtained explicit replace
confirmation. DICOM SEG/RTSTRUCT and layered segmentation export are outside this export path.
For interoperability, the NIfTI writer selects the smallest lossless integer storage
type rather than exposing the owner's internal `int64` working representation.

## Sharing segmentations between images

Choose one **reference image** (or an independent mask canvas) to anchor the original
mask coordinates. **Associate with images…** selects additional images and which
labels appear on each. All labels are selected by default for a checked image.
**Labels…** allows a subset. Unchecking the reference's display membership does not
change the coordinate anchor. Already-open images in Add require the explicit
**Add already-open images…** button. Replace excludes them. Removed/ignored batch
targets invalidate the review until their memberships are removed or the images restored.

Prepare and preview includes every associated image, its overlay when ready, and
its alignment status. PET previews use their own automatic source-value range/Hot
map. An association is ready with a validated shared nonempty frame UID or the
existing reviewed pair alignment. Otherwise it remains **pending** and renders no
foreign mask. PET/CT alignment can be reviewed through Link or the Fusion window.
changing/removing it immediately updates masks. Mere matching filenames, shapes,
affines or study UIDs never create an additional coordinate relationship. Generic
file pairs without shared frame metadata or a supported reviewed relationship stay
pending as additional targets. Their first reviewed mask/reference attachment remains
supported. This does not add file registration or expand scrolling sync eligibility.

**Segment → Associated series…** edits memberships and label subsets later, with an
optional isolated preview. Select a mask or label in the tree. With no selection,
choose from all imported masks, including masks with no current memberships. A fused
view inherits the selection on its CT reference, so selecting PET alone does not add
the mask to CT-based fusion. Label visibility is shared across associated images.
per-image subsets determine which labels belong there. Association edits do not move
cells or change source pixels, geometry, W/L, PET display, slabs or Sync.

One mask identity/array is retained. Reimport in Add merges memberships and preserves
the original reference and visibility. It does not overwrite existing subsets with a
narrower selection. Use Associated series to remove/narrow memberships. A previously
independent mask may acquire its first reviewed reference on reimport. Native mask
canvases continue to display the original grid. Projects restore actual edited masks and associations. Editing replaces committed
read-only arrays on the same original grid. Previews never mutate committed snapshots.
Add/reimport preserves existing voxel edits and properties. Import or association
commits clear transient segmentation history to retain a coherent undo boundary.

## Suggested references

Suggestions require a local source reference or an exact filename identifier,
plus compatible physical geometry. For example, `Case-021_CT.nii.gz` and
`Case-021_Segmentation_Multiclass.nii.gz` retain the same identifier after common
image/mask tokens are removed. Case numbers are not fuzzy-matched. Identical grids
alone never preselect a reference, and filenames do not prove patient identity.

One plausible reference is marked **Suggested — review required**. The status
distinguishes a matching grid from required nearest-neighbour resampling. Multiple
plausible images/components, incompatible geometry or unresolved declared sources
remain **Needs selection**. The reviewer can explicitly choose an independent view.
Review confirmation and the existing overlay preview remain required before a
mask/image association is imported. Existing images are never automatically searched.

## Supported formats

| Source | Behavior |
| --- | --- |
| DICOM (`.dcm`, `.dicom`, `.ima`, extensionless) | Existing scalar grayscale classic/enhanced/multiframe loader, original geometry, rescale and PET units. Compressed decoder plugins included through pylibjpeg. |
| NIfTI-1/2 (`.nii`, `.nii.gz`, paired `.hdr/.img`, including gzip pairs) | Scalar images or binary/multiclass labelmaps. Header scaling retained. RAS+ coordinates converted to LPS. metre/micron units converted to mm. |
| Analyze (`.hdr/.img`) | Scalar images or masks. Review required for header-derived coordinates, which are not a reliable registered patient frame. |
| NRRD (`.nrrd`, `.nhdr`) | Scalar images/masks. Supported physical space units converted to mm. Missing units require review. Single-layer Slicer label names/colors are retained when present. |
| MetaImage (`.mha`, `.mhd`) | Scalar images/masks. Detached raw companions read by the format adapter. Confirm millimetre units during review. |
| FreeSurfer (`.mgh`, `.mgz`) | Scalar volumes/components or integer labelmaps using the source affine. |
| PNG, JPEG, BMP, TIFF, GIF, WebP | Grayscale bit depth or RGB colors retained. Raster/animation frames become separate entries, without invented slice spacing or patient coordinates. Alpha is composited on black. |

Two-dimensional NRRD/MetaImage sources display without invented 3D patient geometry.
3D association/segmentation import requires a volume with a declared spatial affine.
Real scalar NIfTI dimensions 2–5, and separable 4D or vector NRRD/MetaImage
components, are split into separate spatial entries. Time/channel dimensions never
become fake spatial slices. NIfTI imports are bounded to 256 components per file.
Integer labelmaps support up to 4096 nonzero labels. Continuous probability maps,
complex-valued data, DICOM SEG/RTSTRUCT, layered overlapping Slicer segmentations,
and arbitrary vector/tensor interpretation require future dedicated adapters.
Unsupported/corrupt files and companions are listed in review, not silently accepted.

Generic file images retain their source values and use scalar W/L. They are not
automatically declared CT, HU, PET or SUV. CT presets are available as
explicit numeric display choices for these scalar images in Display settings,
including images with attached masks. Presets do not calibrate or relabel data.
Color images and segmentation canvases have no quantitative scalar volume or slab
projection. Independently opened masks use their own valid physical grid for MPR,
same-series sync, crosshair and locators. Attached masks follow their reference's
navigation. CT-reference masks also appear in its fused views. There is no new
automatic cross-image sync relationship for unrelated file sources.

Sheared image affines retain native source viewing without orthogonal MPR.
Sheared masks may be sampled onto a reviewed valid reference, keeping the full
original affine. Independent mask MPR requires an orthogonal grid. On slabs,
labels come from the **centre plane**, rather than being projected through depth.

NIfTI names accept `<stem>_labels.json` or same-stem `.json`:
`{"labels":{"7":"Region A","42":"Region B"}}`, a `segments` list with
`label`/`name` fields, or a compact integer-key dictionary. Optional RGB colors in
the segments list are supported. PiriView's version-1 label sidecar also records
the segmentation title, stable label IDs and byte RGB components. Open/import review
initially selects **Segmentation only** for a recognized PiriView labelmap. Choose
the destination reference or an independent view in the usual review. Missing names
fall back to the filename and numerical label names. Unreadable optional label metadata
produces a notice. See [selective export](SELECTIVE_EXPORT.md) for binary mappings
and the distinction between exported source identities and reviewed memberships.

Open a [reconstructed scalar map](manual/mapreview.md) as a separate image. Keep the original images and any linked project intact. Where an older project needs an unsupported private source, open it in a compatible version and export standard images and masks before starting a new project. Check sample values, geometry and units before analysis.
