# Frequently asked questions

## Installation and access

### How do I install PiriView?

Use a trusted Windows x64 setup package when available. The practice archive contains no installer. If you already have the application, launch it from Start. See [Windows installation](docs/manual/install.md).

### Do I need Python or Anaconda?

The Windows desktop package includes its own runtime. No separate installation of Python or Anaconda is needed. Only users running from source need the [advanced setup](docs/INSTALLATION.md). See [requirements](docs/manual/requirements.md).

### Do I need an account?

No. Look for **Local workspace (no account)** on startup. Save before switching to optional collaboration. A service must be configured separately. See [local access](docs/manual/requirements.md). [Local and team access](docs/manual/identity.md).

### Can I work offline?

Yes. Open local images, projects and Help without signing in. Additional downloads, GitHub and online collaboration require connectivity. Previously installed compatible AI tools can use local data. See [offline use](docs/manual/requirements.md).

### Can I repair the application without losing projects?

Back up the profile and case files first. Exit, use the same installer family and directory, then check About and reopen a copy. Keep projects outside the program directory. See [repair and removal](docs/manual/install.md).

## Opening a study

### How do I open an imaging study?

Press **Ctrl+O** and use **Add files…** or **Add folder…**. Folders include subfolders. Check series, roles and preview before opening. Use Ctrl+Shift+O instead for a saved workspace. See [import](docs/manual/import.md).

### What is the difference between Add and Replace?

Add keeps the current workspace. Replace clears its series, labels and view state after successful review and confirmation. Save first. Removing a pending row alone leaves the live study intact. See [open modes](docs/manual/import.md).

### How do I add a mask to an open image?

Use Add mode, choose **Segmentation only** and **Use an already-open image…**. Pick the correct source. Review the association and check several planes. See [matching a mask](docs/manual/preview.md).

### Why is my segmentation not aligned?

Check the reference, origin, axis directions and spacing. Equal sizes and similar filenames are insufficient. Cancel if the overlay is displaced. The tutorial Offset file demonstrates a deliberate [geometry mismatch](docs/manual/geometry.md).

### Why are values different after import?

Check the selected source, header scaling, unit metadata, resampling and modality. A display preset does not calibrate values. See [display values](docs/manual/window.md) and [DICOM rescaling](docs/manual/lungscale.md).

## Viewing and measurement

### How do I change window and level?

Choose **Window / Level** and left-drag. Horizontal movement changes width and vertical movement changes the centre. Use **Display settings → Reset W/L** to start over. See [contrast](docs/manual/window.md).

### How do I recover a zoomed or displaced view?

Select the view and use **Fit image**. For unintended rotation use Shift+0 with the viewport focused. With Ctrl held, the wheel zooms instead of scrolling slices. See [navigation](docs/manual/navigate.md).

### How do I synchronize two views?

Display the same series in two cells in the same orientation. Include both under **Sync settings**, enable **Sync scrolling** and check the linked count. Different series need a supported relationship. See [synchronization](docs/manual/sync.md).

### Why is a measurement displayed in millimetres?

The ruler uses physical geometry. Zoom changes the apparent size, while spacing determines the physical separation. Check that the source has trustworthy spacing. See [distance calculation](docs/manual/distance.md).

### Why does my ruler show 59.96 instead of 60?

The pointer may land a fraction of a voxel from the centre. Zoom in and reposition the endpoints. The overlay rounds the calculated value to two decimals. See [the worked example](docs/manual/distance.md).

## Labels and editing

### Why is a segmentation unavailable?

Check the active source, reference association, label visibility, lock and permissions. Select a child label under a writable segmentation. Data without suitable physical geometry can restrict editing. See [creating a label](docs/manual/paint.md).

### How can I change the brush size or colour?

In Manual mode change **Diameter** in millimetres. Select the child label and use **Segment color**. The colour belongs to the label. Choose a contrasting shade. See [manual painting](docs/manual/paint.md).

### Can I undo an eraser stroke?

Yes. Release the mouse and choose **Undo segmentation action** in the Segmentation palette. Press Esc during a stroke to abandon it. Save important results before importing more data because history can clear. See [editing](docs/manual/erase.md).

### Why is a Smart Seeded result still pending?

With **Preview before Apply** enabled, inspect the proposed region across slices. **Accept preview** commits it. **Cancel preview** discards it. Save the project after accepting. See [committing edits](docs/manual/save.md).

### How do I save a mask separately?

Select a label and use **Export segmentation…** for NIfTI or NRRD. A binary export isolates one label. Keep the NIfTI label companion with the image. Save the project too if you need the workspace. See [segmentation export](docs/manual/erase.md).

## Projects and portability

### How do I save my project?

Finish pending edits and press Ctrl+S. Choose a writable location for the first save. Use Ctrl+Shift+S for another copy. Reopen with Ctrl+Shift+O and check the results. See [project saving](docs/manual/save.md). [Save a separate interpretation](docs/manual/projectcopy.md).

### Why can PiriView no longer find my original images?

The project can reference files outside it. A move, rename, disconnected drive or changed file can break verification. Reconnect storage first. See [source references](docs/manual/recover.md).

### How can I recover a missing source?

Choose **Locate file…** for an exact original or **Search folder…** for a small directory tree. Continue only after verification. A fresh conversion may differ. If necessary restore the original from backup. See [recovery practice](docs/manual/recover.md).

### What should I back up?

Keep images, companions, projects, case folders and the protected configuration directory including `local/identity.seed`. Never share the seed. Losing it can prevent access to local Batch work. See [backups](docs/manual/backup.md).

### Why is a project inaccessible?

Check the original local profile, service, team role or assignment. Ask the owner to check membership. Changing a username cannot restore access. There is no automatic ownership reassignment. See [identity and access](docs/manual/backup.md). [Changing computers](docs/manual/profilebackup.md).

## Diagnostics and responsible use

### Why does 3D rendering fail to open?

Windows needs desktop OpenGL 3.2 or newer. Check drivers and try the physical desktop. For an installed copy use PiriView Diagnostics. Source users should check their environment and optional dependencies. See [diagnostic steps](docs/manual/support.md) and [3D startup](docs/manual/startfail.md).

### Where do I find diagnostic information?

Check **Help → About PiriView** for the version. Run **PiriView Diagnostics** from Start for the installed package. Keep the resulting ZIP private. Record the first failure without exposing paths. See [troubleshooting](docs/manual/support.md).

### How can I report a problem?

For ordinary bugs use **Help → Report an Issue** with a synthetic example. Never submit patient data, identifiable screenshots, credentials or sensitive project files. Use GitHub private vulnerability reporting only when enabled. Otherwise keep details private. See [reporting](docs/manual/support.md).

### Can I share exports?

Review permissions, filenames, pixels, headers, sidecars and authorship. Removing names alone cannot anonymize data. Protect your [case files](docs/manual/backup.md) and review [export choices](docs/SELECTIVE_EXPORT.md).

### How should I cite PiriView and what are the license terms?

Choose **Help → Cite PiriView → Copy citation**. Record methods and third-party models separately. Citation is voluntary. Owner-controlled material uses GPL-3.0-only. See [Help](docs/manual/help.md), [License](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).

## Help and additional tools

### How can I search without going online?

Press F1 and use **Search all Help** to search chapters and FAQ answers. **Find in page** searches the current topic. External links need a connection. See [offline Help](docs/manual/help.md).

### Why is my AI model list empty?

No trained AI models are included. Install a compatible runtime through AI Engines and train with AI Experiment or import trusted models in AI Models. An engine supplies no weights. See [requirements](docs/manual/requirements.md) and the [guide](docs/USER_GUIDE.md).

### Where are my models after signing in?

Each profile has its own registry and runtime. Save first and return to the original profile. Transfer only authorized models through supported export and import operations. Verify provenance and checksums. See [session changes](docs/manual/requirements.md). [Transfer a model](docs/manual/aitransfer.md).

### Can I use Signal as a second image?

Yes. Open it separately as Image. It shares the Thorax grid, but no automatic synchronization or registration is implied. Its synthetic values have no clinical units. See the [practice case](docs/reference/case.md).

### What if an illustration fails to load?

Choose another page, then return to the figure. If the problem persists, check the installed version and repair from the trusted package. A network connection is unnecessary to read bundled figures. See [Help navigation](docs/manual/help.md).

## Files, series and geometry

### Why did one folder produce three series?

A folder can hold several examinations and acquisitions. Check the study and series identifiers. In the practice Study, two CT stacks and a single multiframe PT object correctly produce three rows. See [Open and inspect a DICOM study](docs/manual/study.md).

### Why does an image header open without its data?

A detached header can point to another file. Restore the matching image or raw data beside the header using the original relative path. Reopen the pair and check dimensions before accepting. See [Choose a file format and component](docs/manual/formats.md).

### What if a compressed series will not decode?

Read the transfer syntax and error. Verify that the installation includes a suitable decoder. Try the RLE example separately. If the encoding remains unsupported, request a lossless export that preserves geometry and scaling. See [Choose a file format and component](docs/manual/formats.md).

### Why did adding another file leave the row count unchanged?

Exact duplicates can be skipped. Additional objects of a pending DICOM series can join one row. Check the image count. To replace an incomplete loaded series, save work and import the complete stack together in a fresh session. See [Open and inspect a DICOM study](docs/manual/study.md).

### Why do slice numbers disagree with filenames?

Compare the positions and directions in the metadata. Physical order can run opposite to instance numbering. Check the first and last positions. Recover missing headers before using physical measurements. See [Read the geometry and values](docs/manual/headers.md).

## Masks and reconstructed images

### Why is a labelmap grey instead of coloured?

Reopen it as Segmentation only and select the intended image. Check the nonzero integer labels and their names in preview. An Image row is treated as intensities. See [Build an import list](docs/manual/import.md).

### Can I inspect a mask without selecting a reference?

Choose Independent segmentation view for a suitable spatial labelmap. Check its orientation, layers and extents. Use Associated series later to review the intended image. Independent viewing cannot prove a match. See [Associate a mask with several images](docs/manual/associations.md).

### Why does one associated image have no labels?

Check whether the relationship is pending. Review the reference, memberships, per-image subsets and shared visibility. When working on a fusion, check the CT membership first. See [Associate a mask with several images](docs/manual/associations.md).

### Why is there only one image series?

The import list groups the stored slices by series. To add an iodine map, export it as a separate scalar image and select that series too. See [Check a single reconstructed series](docs/manual/singlemap.md).

### How can I check rescaling on import?

Compare a known point with the stored pixel multiplied by its slope plus the intercept. Check frame-specific values. Do not apply a second transform to decoded samples. See [Check a single reconstructed series](docs/manual/singlemap.md).

## Managing a comparison

### Can I remove a source and keep its fusion?

Save a project copy and inspect Remove series. A dependent fusion can be removed along with the source. If you only need a different picture, double-click another thumbnail for that cell. See [Manage the series list](docs/manual/series.md).

### Is it safe to share a copied series report?

Review the text locally. Descriptions and identifiers can survive in the report. Slice metadata can also contain sensitive information. Reproduce the problem with the practice files before sharing an example. See [Read the geometry and values](docs/manual/headers.md).

### Can I rename or drag a thumbnail into a view?

Select the destination cell and double-click the thumbnail. Original series have no general rename or drag-to-assign command in Standard Viewer. Choose a descriptive Series name for a new fusion. See [Manage the series list](docs/manual/series.md).

### How do I pan without opening the slice menu?

Hold the middle button and drag, or use Pan / move image and left-drag. A right-drag pans too. A stationary right-click can open a menu. See [Navigate with the mouse and keyboard](docs/manual/gestures.md).

### Why did Shift rotate the image while I drew?

Shift alone with a left-drag is display rotation. Press Escape before releasing to cancel, or focus the image and press Shift+0. Use Ctrl+Shift for the first press inside an existing ROI. See [Navigate with the mouse and keyboard](docs/manual/gestures.md).

## Intensity and position

### Can changing a window change the mean of an existing ROI?

Compare the same saved region before and after Reset W/L. Windowing leaves the scalar samples intact. Changing a slab, moving the shape or drawing a new window-guided contour can change the samples. See [Set a reproducible window](docs/manual/contrast.md).

### Why is PET shown in Bq/mL instead of SUV?

Read Source units and verify the acquisition records. A PET colour scale cannot supply weight, dose or timing. Preserve the recorded unit when calibration is incomplete. See [Separate display from calibration](docs/manual/calibration.md).

### Why are the cursor coordinates one higher than the file indices?

The viewer starts at one. Subtract one and put the column before the row for the tutorial array. Row 122, Col 60 on image 33 corresponds to (59, 121, 32). See [Read a single sample](docs/manual/sampling.md).

### Why does a linked view sometimes stay on the same image?

Compare slice intervals. A thicker target can be closest to two adjacent source slices. Move several steps in the common coverage and check the linked count. See [Synchronize different slice spacings](docs/manual/linked.md).

### When should I remove a coordinate link?

Remove the declaration if the assumed coordinates are uncertain or incorrect. Check crosshairs, masks and dependent views again. An incorrect mapping needs independent review before further use. See [Check a coordinate relationship](docs/manual/linking.md).

## Reconstruction and projections

### Why are Cor and Sag unavailable?

Check for an actual 3D volume, regular positions and valid orthogonal geometry. A raster frame or a sheared source may only offer native display. Recheck the export before converting. See [Understand a reconstructed image](docs/manual/grid.md).

### Why does 10 mm show only five planes?

At 2 mm spacing, two neighbours fit within each 5 mm half-width. Add the centre plane. At an edge fewer planes are available. Hover over the projection readout for the count and span. See [Project a slab of slices](docs/manual/slabs.md).

### Why does a bright projection extend beyond the mask?

The mask follows the centre plane. A MIP can capture a maximum from another depth. Turn Slab Off and examine consecutive thin sections before changing the segmentation. See [Project a slab of slices](docs/manual/slabs.md).

### Why will the oblique angle apply to only one view?

Assign the source to the destination first. Enable Sync, include compatible visible views and choose the linked-orientation checkbox. Exclude an incompatible peer and retry. See [Refine the stack and linked views](docs/manual/tilt.md).

### Does a ruler on a projection give a 3D distance?

It measures on the displayed plane. The two features may originate at different depths. Turn projection off and check their locations in crossing planes before quoting a distance. See [Measure, preserve and export a view](docs/manual/planeuse.md).

## Fusion and alignment

### Why is the CT reference list empty?

Use a verified CT volume with regular geometry. For the separate synthetic exercise, reimport Thorax with Confirm CT modality checked. Leave Signal as Image. Do not assign arbitrary sources to CT. See [Prepare the original practice pair](docs/manual/pairing.md).

### Must I move one CT before adding a fusion?

Inspect all three planes. If the original coordinates agree, leave them unchanged and confirm the review. Moving an already aligned source introduces an error. See [Overlay a second CT](docs/manual/ctpair.md).

### Why does Fusion ask me to reopen it?

The source catalogue or alignment changed after the preview began. Close the stale window and choose the pair again. Recheck landmarks and consent to the new preview. See [Edit, save or remove a pair](docs/manual/paircare.md).

### How can I check the sign of a translation?

Use the synthetic pair. Try +10 mm in X and follow the L marker. Reset to original coordinates afterwards. Test several depths and off-centre landmarks before accepting any real adjustment. See [Test and reverse a manual shift](docs/manual/alignment.md).

### Can I hide the colour without losing alignment?

Clear Show fused overlay to see CT alone. Restore it and check opacity. For a moving comparison enable Curtain. A material map can tint even zero-valued pixels. See [Set independent layer displays](docs/manual/mapping.md).

## Measurements and region estimates

### How can I recover an annotation on a different slice?

Click its row in Measure after selecting a destination cell. Check the recalled source and plane. Use Select / edit measurement to move the body, handles or label separately. See [Recall, edit and remove an annotation](docs/manual/edit.md).

### How can I draw inside an existing ROI without moving it?

Choose the desired ROI tool and hold Ctrl+Shift at the initial press. If the older outline moved, undo that edit and retry after zooming in. See [Recall, edit and remove an annotation](docs/manual/edit.md).

### Where are the angle and point tools?

Standard Viewer provides a distance ruler, regions, arrows and text. Read a point in the status bar and record its coordinates. There is no separate angle tool. A display rotation is not a measured anatomical angle. See [Read a single sample](docs/manual/sampling.md).

### Why does my fused view show only one ROI mean?

Select an ROI created on the fusion and enable Mean. A CT-only region can remain visible there. Check the layer headings and finite counts. Missing overlap can leave no usable overlay samples. See [Read both layers of a fused ROI](docs/manual/pairedroi.md).

### Why does the area differ from π times radius squared?

The ordinary plane estimate counts covered sample centres. Compare Pixel count times physical cell area. A small shift changes which edge pixels qualify even at the same radius. See [Interpret area, axes and intensity](docs/manual/arithmetic.md).

## Assisted regions and saved work

### Why did the magnetic path jump across the boundary?

Use closer anchors, reduce the search margin and try Source values. For Current window, set contrast before the first anchor. Review the closing edge before applying. See [Guide a contour along an edge](docs/manual/magnetic.md).

### Why did Smart ROI include nearby tissue?

A connected path of similar samples or two different tissues in the seed disk can expand the region. Reduce the radius or tolerance, check the area cap and examine the entire contour. See [Adjust and extend a Smart ROI](docs/manual/grow.md).

### Can I extend one Smart ROI with several seeds?

Recall the target on its original plane, choose Smart ROI and turn on Add to ROI. Review the union and apply. Turn the option off before drawing a separate region. See [Adjust and extend a Smart ROI](docs/manual/grow.md).

### Why did my seed produce almost no area?

Check the active source and Max. area in square centimetres. With a zero-radius seed, SD is zero. Set a meaningful minimum tolerance in source units. Try the verified Thorax example. See [Grow and review a Smart ROI](docs/manual/smart.md).

### Why are my measurements absent from the NIfTI export?

Save the project to preserve editable annotations. Image and mask exports preserve their own grids. Record the measurement method, units and results separately. The Measure list has no dedicated result-table export. See [Reopen the measurement session](docs/manual/roundtrip.md).

## Editing targets and visibility

### Why can I see the label but the brush is disabled?

Select a writable child in the active image. Check Lock, visibility, membership, case access and unfinished edits. Use a native plane with Slab Off. See [Protect the reference before editing](docs/manual/protect.md).

### Why did a label disappear from several images?

Its visibility tick is shared. Restore it and check Associated series if only one image is missing the label. Inspect the centre plane when using a slab. See [Find the active editing target](docs/manual/tree.md).

### Why does the brush look too big after I change views?

Diameter is in millimetres. Check spacing and zoom. Thick slices change the number of pixel steps covered on a reformatted view. See [Predict the brush footprint](docs/manual/footprint.md).

### How can I preserve two overlapping labels?

Keep separate maps to preserve both assignments. Combine creates an exclusive map. Review list order and the collision policy before proceeding. See [Combine two labelmaps safely](docs/manual/combining.md).

### Why can’t I undo an earlier operation?

Finish the current gesture and check palette focus. Pending seeds take priority. Reopening does not restore an editing session’s Undo stack. Recover the clean project if required. See [Protect the reference before editing](docs/manual/protect.md).

## Thresholds and growth

### Why did a threshold reach distant structures?

A global test includes every eligible position in its scope. Undo and restrict the slice range or use a connected seed. Narrowing a later Add cannot clear earlier additions. See [Apply a range through the volume](docs/manual/rangelab.md).

### Why do bright areas fail my threshold?

Check source values, both enabled fusion intervals and locked regions. A display window can make different numerical values look identical. See [Choose intensity limits](docs/manual/interval.md).

### Why does a seed leak into the next object?

An eligible bridge may join the structures. Try fewer neighbours, more contacts or Compact. Inspect the new edge because these changes can also exclude target voxels. See [Repair leakage without losing the rim](docs/manual/leak.md).

### Why is Smart Seeded 3D different on the next click?

The sampled sphere moves with the seed. Compare diameter, location, remembered modes, corrected intervals and remaining volume allowance. Keep all other inputs fixed. See [Understand the adaptive interval](docs/manual/estimate.md).

### Why is segmentation processing slow?

Large regions, wide intervals, many neighbours and repeated previews increase work. Reduce the slice extent, start with one seed and shrink an oversized sampling neighbourhood. See [Diagnose a stopped or slow grow](docs/manual/seedfailure.md).

## Preview and contour decisions

### How do I reverse one seed without erasing the mask?

Use Undo last seed or highlight a row and choose Remove selected seed. After acceptance, ordinary Undo reverses the combined edit. See [Refine a preview with several seeds](docs/manual/multiseed.md).

### Why does the accepted mask look different from the preview?

Compare the same plane and target. The preview reports proposed changes. Existing label voxels remain visible after Add. Wait for recomputation and check for a cancelled or stale draft. See [Refine a preview with several seeds](docs/manual/multiseed.md).

### Why did closing a contour leave the label empty?

Closing saves a key. Review its slice and anchors, edit if needed, then apply interpolation to write voxels. See [Close magnetic contour keys](docs/manual/keys.md).

### Why did the boundary move away from the interpolated shape?

Follow image edges allows local movement. Reduce Maximum movement, switch off edge following or add a closer key and review the interval. See [Interpolate and inspect the result](docs/manual/tween.md).

### Can Replace remove a separate piece outside the outline?

Yes. Replace between keys can clear the active label outside the outline within the interval. Save a copy first. Use Add to keep other parts. See [Interpolate and inspect the result](docs/manual/tween.md).

## Elements and postprocessing

### Can I put selected elements in a label I already have?

Yes. Choose an unlocked destination in the same segmentation associated with the active image. Moving removes those positions from the source. See [Move pieces between labels](docs/manual/transfer.md).

### Why do two separate spots appear as one element?

Look above and below the slice. Even one shared-face path can connect the spots. Inspect the highlight and refresh after correcting the bridge. See [Count disconnected elements](docs/manual/islands.md).

### Why did a thin branch vanish after Opening?

Erosion removed its core. Subsequent dilation could not restore it. Undo and retry at a smaller radius. See [Separate a neck or bridge a gap](docs/manual/order.md).

### Why did my small structure disappear during cleanup?

Check the physical limit and whether filtering ran on each slice. Use True 3D to consider connections across slices or move the desired piece aside first. See [Filter by size or rank](docs/manual/filterpieces.md).

### Why does smoothing change measured volume?

The blurred binary field is thresholded again. Count additions as well as losses and compare the result with a saved baseline. See [Smooth a jagged edge](docs/manual/smoothmask.md).

## Originals and masked images

### How do I preserve the original segmentation?

Save a clean project before in-place edits. A Lung package creates a separate numbered result. Review its source and recipe before comparing volumes. See [Recognize a reusable Lung package](docs/manual/packages.md).

### Why is the cropped image centred differently?

The smaller field fills the viewport. The crop origin moves with its first retained position. Match physical locations instead of copying slice numbers. See [Check what the crop preserves](docs/manual/validity.md).

### Does masking a fusion keep both sources?

The operation applies the selected region to both numerical layers. Check each grid and alignment. The screen blend is unsuitable as a scalar export. See [Use and export a derived series](docs/manual/bundle.md).

### Why did a hidden label appear in a masked result?

The dialog has its own checkboxes. Clear Selection and choose the intended labels explicitly. Recreate from the original if the wrong union was used. See [Create a masked image](docs/manual/masklab.md).

### How do I distinguish true zeros from excluded background?

Check finite counts and exported validity maps. Masked-out samples use NaN. A valid zero contributes to the mean. See [Check what the crop preserves](docs/manual/validity.md).

## Interoperability

### Why is there no image folder in a masks-only export?

Only selected outputs create populated folders. Check the case manifest and enable Export image NIfTI if the image is also required. See [Export several images and masks](docs/manual/exportgroup.md).

### Why did an exported label change from 3 to 1?

Selected binary output uses 1 for foreground. Keep the companion for the original mapping or export the complete multiclass map. See [Choose the right export](docs/manual/writeout.md).

### Why are exported names generic?

Names are optional. Inspect the names option and keep each matching JSON beside its mask. Review files and provenance for identifiers before sharing. See [Export several images and masks](docs/manual/exportgroup.md).

### Why is my fused view absent from image export?

A virtual blend has no single numerical grid. Select the originals or export the numerical package for a masked fusion. See [Use and export a derived series](docs/manual/bundle.md).

### Why is an imported segmentation offset or mirrored?

Review the chosen reference, origin, orientation, units and spacing. Equal shape cannot prove alignment. Cancel and inspect the original geometry before editing. See [Import integer labels on the right grid](docs/manual/readmask.md).

## Statistics and interpretation

### Why are there fewer finite samples than region positions?

Subtract uncovered positions, then excluded nonfinite samples. Physical geometry can still include those locations. See [Count positions, samples and volume](docs/manual/counts.md).

### Why does the area stay fixed when I scroll?

Capture slice freezes the plane. Navigate to the desired section, capture it again and run a new calculation. See [Measure one label](docs/manual/runstats.md).

### Why are the same label’s results different between images?

Check source units, calibration, registration, coverage and interpolation. Two sources can sample the same physical position differently. See [Select more regions and sources](docs/manual/statinputs.md).

### Why is my measured sphere smaller than the formula predicts?

The mask counts discrete voxel centres. Check spacing, the radius test and the final voxel count before comparing with continuous geometry. See [Count positions, samples and volume](docs/manual/counts.md).

### Do more decimal places improve the calculation?

They change the table and clipboard display. Export the recorded values for numerical comparisons. See [Pick metrics and save settings](docs/manual/defaults.md).

## Distributions and saved calculations

### What happens to values beyond the histogram edges?

Underflow and overflow are separate categories in entropy and uniformity. Zoom does not discard observations or change the denominator. See [Read a histogram without changing the data](docs/manual/frequency.md).

### Is the reported surface taken from the rendered mesh?

It counts exposed physical voxel faces, including internal cavity walls. A smoothed display can show a different contour. See [Interpret the surface and centre](docs/manual/surfacearea.md).

### Why is skewness missing on a uniform object?

Its SD is zero. Standardized moments require division by SD. A valid constant region still has a mean and zero variance. See [Interpret the mean and variation](docs/manual/moments.md).

### Why does a saved result differ from my current selection?

A tab retains its original inputs. Review Details and freshness. Rerun after changing data, calibration or scope. See [Review, copy and export a run](docs/manual/resultswindow.md).

## Modality and mask comparisons

### Why is SUVbw peak unavailable?

Check calibration, volume scope and finite support for complete 1 mL spheres. A sphere may extend beyond the selected label and the source. See [Interpret PET uptake and peak](docs/manual/uptake.md).

### Can I use FDG metrics for another tracer?

Those measures require confirmed FDG. For another tracer review the general PET volume and uptake product with the recorded selection rule. See [Interpret PET uptake and peak](docs/manual/uptake.md).

### Can I use HU after choosing a CT window?

A window changes display only. Use calibrated source evidence. Keep uncalibrated values in their declared units. See [Check calibration and CT ranges](docs/manual/calibrated.md).

### What happens when only one comparison mask is empty?

Dice and IoU are zero. A missing denominator leaves the corresponding ratio unavailable. A missing surface prevents boundary distances. See [Measure overlap on a common grid](docs/manual/agreement.md).

## Combining cases

### Why do micro and macro overlap differ?

Macro averages eligible cases equally. Micro pools voxel counts, so a large case can dominate. Check empty cases and group assignments. See [Compare boundaries and summarize cases](docs/manual/surfacescore.md).

### Can I pool surface distances using TP, FP and FN?

No. Overlap counts omit physical face locations and areas. Keep the case-level surface values and tolerance with the summary. See [Compare boundaries and summarize cases](docs/manual/surfacescore.md).

### Why is the maximum slice one below the viewer number?

The maximum slice metric uses a zero-based native index. The displayed image counter starts at one. Check the same plane and orientation before adding one. See [Measure the longest extent](docs/manual/dimensions.md).

## Starting and navigating 3D

### Why is my open image missing from 3D Source?

Choose an associated segmentation or reviewed fusion. A plain series alone does not populate this menu. See [Select the right source](docs/manual/scene.md).

### Why did a 2D edit fail to update my open scene?

The child uses a snapshot. A mask replacement can close it. Reopen after edits and recheck the selected source. See [Close, edit and reopen](docs/manual/snapshot.md).

### Why can a remote session fail when the same PC works locally?

The remote session can expose a different graphics context. Test the physical desktop and verify desktop OpenGL 3.2 or newer on Windows. See [Check the display and graphics driver](docs/manual/graphics.md).

### How do I find an object after zooming too far?

Release modifiers and choose Fit. Disable clipping and check visibility if the scene remains empty. See [Navigate and recover the view](docs/manual/gestures3d.md).

### Which side am I looking at?

Check the near cube face against the original slice markers. Left and Right camera names can differ from the facing LPS letter. See [Turn one object three ways](docs/manual/orbit.md).

## Surfaces and inner structures

### Why does a solid segmentation look hollow?

A clipped mesh exposes its back wall. Show a segmentation cut face and inspect adjacent slices before assuming an actual hole. See [Separate a hollow mask from an open cut](docs/manual/hollow.md).

### How can I see several structures at once?

Choose a parent map. Tick multiple labels in Segments and check both opacity controls. A different segmentation requires another scene. See [Reveal several internal targets](docs/manual/nested.md).

### Can I make only the outer structure transparent?

Keep All surfaces at 100%. Choose the outer Segment and lower Surface opacity. Hide an obstructing cut face separately. See [Reveal several internal targets](docs/manual/nested.md).

### How can I reduce mesh cost without altering the mask?

Request moderate triangle reduction. Compare thin branches with the 0% result. Smoothing rounds corners by moving display vertices. See [Smooth and simplify a surface](docs/manual/triangles.md).

### Does smoothing the view change my measured volume?

Mesh smoothing leaves voxel membership unchanged. Applying segmentation postprocessing can change it. Compare whole-volume counts on the same label. See [Test what changes a measurement](docs/manual/unchanged.md).

## Volumes and sections

### Why is the cube visible but the view empty?

Fit one checked, opaque label with crop, clipping, face and other layers off. A visible cube alone proves little about the data. See [Recover a missing or misleading layer](docs/manual/black3d.md).

### What does the cut face show outside my segmentation?

Selected segments only restricts coverage. Full image plane can show surrounding image. A face can remain opaque over translucent structures. See [Control the face and the cut separately](docs/manual/faces.md).

### When should I use MIP or MinIP?

Choose MIP for the highest and MinIP for the lowest samples along a ray. Both lose depth. Exterior low values can dominate MinIP. See [Compare the brightest and darkest rays](docs/manual/projection3d.md).

### Why does the overlay extend outside the CT crop?

The box targets CT and a volumetric heatmap. Use Clip all layers for a shared planar cut. See [Limit the volume with a crop box](docs/manual/boxcrop.md).

### Why is the projection mode disabled?

Concurrent CT and fused volumes require Composite. Hide the other volume and switch any volumetric heatmap to Surface or Off. See [Blend a reviewed overlay](docs/manual/fusion3d.md).

## Quantitative colour and coverage

### How is a surface heatmap value calculated?

The final vertex maps into the scalar grid. Trilinear sampling can involve eight neighbours, including positions outside the label. See [Trace a colour to its source](docs/manual/samples3d.md).

### How does a heatmap choose its value range?

A reference image supplies its display window. An overlay supplies the recorded range. Set fixed limits and the same map for comparisons. See [Hold the data fixed and change its colours](docs/manual/colourspan.md).

### Why are parts of a heatmap grey?

A boundary may sample outside finite coverage. On a surface that appears grey. In a volume unsupported positions are transparent. See [Interpret excluded scalar samples](docs/manual/missing3d.md).

### Why do low values vanish in Volume?

Linear ramp gives the lower endpoint zero opacity. Try Uniform to separate a low value from missing coverage. See [Shape the opacity curve](docs/manual/curve3d.md).

### Why do two small targets appear joined?

Reduced blocks retain the highest supported selected value. Try Original resolution and confirm separation in the mask. See [Choose a heatmap resolution](docs/manual/texture.md).

## Derived scenes and performance

### Why might a masked series fail to open in 3D?

Check the build, selected derived map and exact snapshot error. NaN exclusions are supported in the current scalar reader. Invalid geometry and infinite values are separate failures. See [Separate launch and data errors](docs/manual/startfail.md).

### How do I show only the cleaned perfusion defects?

Select the new POST PROCESS result, check Perfusion defect and clear Normal perfusion. Check the original separately. See [Open the postprocessed defect in 3D](docs/manual/postscene.md).

### Why did the green class grow after cleanup?

The package reconstructs the complement in the valid domain. Compare both counts and their sum. See [Check that the right pieces disappeared](docs/manual/postcheck.md).

### Why is turning my scene slow?

Try one surface, fewer triangles and Interactive ray quality. Volumetric sampling, shading and software rendering can all add work. See [Choose which detail to spend time on](docs/manual/quality3d.md).

### What if a large volume exceeds available memory?

Hide other volumes. Try Automatic or Low resolution for the heatmap. A smaller masked source can help if you verify the new coverage. See [Work within memory limits](docs/manual/capacity.md).

## Saving a rotation

### How do I export a rotating video?

In Animation choose direction, duration, frame rate and resolution. Select Save rotation video and give the MP4 a unique name. See [Save, cancel and check an MP4](docs/manual/writefilm.md).

### How do I keep the target centred throughout a video?

Pick a visible point or use the cut-plane centre. Preview the full orbit and recheck the centre after panning. See [Place the rotation centre](docs/manual/pivot.md).

### Why does the saved rotation differ from preview speed?

The file always covers one turn. Duration and frame rate determine the rounded frame count. Preview speed affects only rehearsal. See [Predict duration and frame count](docs/manual/timing.md).

### How do I improve the movie quality?

Inspect a settled frame, choose a larger preset for more pixels and increase frames per turn for smoother motion. Leave room for the full silhouette. See [Prepare the presentation turn](docs/manual/finalfilm.md).

### Why can MP4 export fail after a working preview?

Preview requires no encoder or destination. Check libx264 availability, writable space and whether the final file is locked. See [Diagnose still and movie failures](docs/manual/filmfail.md).

## Checking and sharing figures

### Why is a successfully encoded movie blank?

An empty scene can still supply valid frames. Check a PNG, inspect the middle of the orbit and verify movement away from the cube. See [Check the pictures as well as the file](docs/manual/playback.md).

### Can a video or figure reveal study details?

Visible content can be identifying. An operating-system capture can include other windows. PiriView PNG metadata can include names and source identifiers. Review before sharing. See [Save and reproduce a PNG figure](docs/manual/png.md).

### Can I export the displayed surface as a mesh?

This window saves RGB PNGs and MP4s. Export the segmentation separately to retain voxel labels. Neither visual format contains a reusable mesh. See [Save and reproduce a PNG figure](docs/manual/png.md).

### Is the starting frame duplicated at the end?

The last capture precedes a full turn by one angular step. Looping supplies the final step back to the start. See [Predict duration and frame count](docs/manual/timing.md).

## Vascular sources and manual paths

### Can I draw a path without a segmentation?

Yes. Select an editable original volume with physical geometry. Manual needs only the image. Segmentation-Guided needs a selected label. See [Draw from bottom to top](docs/manual/straightpath.md).

### Why is New Path unavailable?

Return to the original cell, set Slab Off and finish any previous draft. Check permission to edit. A fusion or derived view cannot start this path. See [Set up the Vascular Workspace](docs/manual/enterartery.md).

### Why do parts of a path disappear on another slice?

The source shows the part near that plane. Use the ordered point list and inspect a second orientation before adding more points. See [Follow a bend through successive levels](docs/manual/curvepath.md).

### Why do neighbouring points move while editing an anchor?

Flexible spreads movement along the arc. Reduce Influence Radius or choose Precise to move a single control. See [Spread a correction along the path](docs/manual/influence.md).

### How can I add a point in the middle rather than at the end?

Select the preceding numbered point, enable Insert After Selected Point and Ctrl+click a clear location on the original. See [Insert, append or remove a point](docs/manual/insertpoint.md).

## Tracking and failed proposals

### Where should I add a guidance point?

At a bend or just inside the intended branch beyond a split. Add points in travel order and retry the proposal. See [Guide, retry or extend a route](docs/manual/extendpath.md).

### Why does the tracker follow a neighbouring vessel?

The alternate route may have similar intensity or better support. Move constraints off the junction and review the new proposal in all three planes. See [Track a bright channel](docs/manual/ctroute.md).

### Why does tracking stop near a low-contrast segment?

Check source signal at each constraint. Widen tolerance cautiously or draw that interval manually. Display windowing cannot create support. See [Tune the image search](docs/manual/ctcost.md).

### How do I recover when tracking exceeds its search budget?

Narrow the request, use closer endpoints and extend an accepted CT result in stages. Cancel Tracking retains the points for a retry. See [Handle a long or weakly enhanced route](docs/manual/budget.md).

### Can guidance bridge a break in a segmentation?

No. Verify six-neighbour connectivity. Correct the selected mask, verify its continuity and generate again. See [Reproduce a failed search](docs/manual/gaproute.md).

## Tracking limits and shape

### Why can a long vessel take much longer to track?

A larger search may require coarse discovery and native refinement. Detours and retries consume the same budget. Split the route at a clear section. See [Handle a long or weakly enhanced route](docs/manual/budget.md).

### Can I generate every branch with one click?

There is no full-tree skeletonization command. Work between chosen endpoints and name each accepted branch. See [Trace inside a selected label](docs/manual/maskroute.md).

### Why does a completed path leave the lumen?

A misplaced control or a chord across a tight turn can leave the channel. Inspect the original and correct or insert the point before smoothing. See [Correct a misplaced point](docs/manual/fixpoint.md).

### Why is my path irregular even after smoothing?

The interpolator passes through the controls. Remove jitter and repeated changes of direction at the source. See [Compare the same anchors before and after](docs/manual/bends.md).

### Why did smoothing change a cross-section?

The represented length and tangent can change. Return to the landmark, check the plane and repeat the measurement. See [Check the reconstruction after editing](docs/manual/bendcheck.md).

## CPR and field of view

### Why does a reconstructed image look broken?

A projected patch can become edge-on. Rotate, inspect a simpler path and compare the original. Check coverage before assuming the vessel is interrupted. See [Investigate missing or overlapping branches](docs/manual/hiddenv.md).

### Why is the CPR shape distorted?

The three modes encode distance and direction differently. Check lateral movement in Stretched and inspect the perpendicular section before interpreting width. See [Choose the right longitudinal view](docs/manual/comparecpr.md).

### Why are the surroundings missing?

Decrease zoom or widen reconstruction FOV. Undefined samples outside the source stay empty, even when the displayed field grows. See [Recover missing surroundings](docs/manual/widefield.md).

### Why can I no longer increase the field of view?

Stretched uses the path and angle to compute available reach. Other views use the shorter grid dimension and a 160 mm ceiling. Check which cell is active. See [Predict the available width](docs/manual/fieldlimits.md).

### How is reconstruction angle different from display rotation?

Physical angle changes the sampled sheet. Shift-drag rotates displayed pixels and overlays together. Reset each separately. See [Turn the picture without resampling](docs/manual/rollpath.md).

## Sections and markers

### Why do orthogonal markers appear to overlap?

A new section can inherit the selected station. Select the intended saved row and move that section or hide its marker. See [Coordinate several saved sections](docs/manual/markersv.md).

### Why does the orthogonal image appear rotated?

Its axes follow a transported frame across the path. Check patient letters, drawing direction and any display rotation. See [Build a moving frame](docs/manual/frames.md).

### Can I use a projected CPR as an anatomical measurement plane?

No. The visible point can hide other depths. Move a section to that location and measure across the vessel. See [Recognize overlap in Projected CPR](docs/manual/projectview.md).

### Why do the image and path appear misaligned?

Check the exact source, path and angle. Hide the overlay, inspect the original and verify the selected route passes through the lumen. See [Read width along a straightened strip](docs/manual/striptips.md).

### Why did the bright lumen disappear with MinIP?

A ray reaching lower background can suppress the bright channel. Reduce thickness and compare against Thin. See [Compare four depth settings](docs/manual/depthv.md).

## Vascular quantification

### How do I confirm a vessel diameter against its orthogonal section?

Verify the path centre, field and exact position. Draw the line across opposing edges through the centre and inspect the original level. See [Measure a reference and a waist](docs/manual/calipers.md).

### How is equivalent diameter calculated?

The graph reports the diameter of a circle with the connected section’s area. It can differ from either axis of an ellipse. See [Read the equivalent diameter graph](docs/manual/diamgraph.md).

### How do I verify the contour used at a narrowing?

Use Segmentation Contour on the same station and label. Inspect the region surrounding the centre and compare area with the graph. See [Convert the actual section boundary](docs/manual/outlinev.md).

### Why do axial and perpendicular diameters differ?

A tilted cylinder cuts an ellipse on an axial plane. Check the tangent before comparing a major axis with a perpendicular diameter. See [Test an oblique cylinder](docs/manual/tiltedtube.md).

### Why did my measurement miss the known diameter?

Check pixel spacing, sampling, path placement and where each endpoint fell. Area from labelled cells need not equal a line across a blurred edge. See [Reconcile four kinds of evidence](docs/manual/comparearea.md).

## Vascular masks and persistence

### Can I edit segmentation on an orthogonal section?

Yes, for a compatible editable label on a settled plane. Inspect the native slices affected by the stroke. CPR overlays are for review. See [Edit a mask on a vessel section](docs/manual/orthopaint.md).

### Why is my segmentation invisible in CPR?

Verify the child label, mapping and visibility. Select Thin on Straightened or Stretched. Projected and thick slabs suppress the layer. See [Check the route against the label](docs/manual/correspond.md).

### Does a break in the diameter graph mean zero area?

No. Hover for the reason. Inspect whether the path lies in the selected component. Hatched stations were never calculated. See [Explain gaps and spikes in a profile](docs/manual/profilegaps.md).

### Why is a saved path missing from the list?

Activate the matching original image and expand Pathlines. Check visibility and reselect the saved row. Confirm you opened the latest project. See [Select, hide and remove safely](docs/manual/pathlist.md).

### What must I save before leaving a case?

Finish each route, accept reviewed proposals, commit annotations and save the project. Verify multiple names on reopen. A mask export alone cannot preserve them. See [Save and verify a vascular project](docs/manual/saveartery.md).

## Lung inputs and alignment

### Why is Load Volumes disabled?

The input mode controls which lists are enabled. Load Volumes can still be clickable with incomplete choices. For Separate volumes choose an eligible CT and a distinct scalar overlay. Otherwise select a reviewed fusion. Read any load error and verify source availability. See [Assign the numerical layers](docs/manual/lungpair.md).

### Why do the lung borders disagree in Fusion?

Matching dimensions can hide a displacement. Inspect several landmarks with the overlay hidden and visible. Check origin, directions, coverage and the selected reconstruction before accepting a manual adjustment. See [Detect a plausible but displaced map](docs/manual/lungshift.md).

### Where did my quantitative overlay go?

Select the fused cell. Enable Show fused overlay, increase opacity, turn off Curtain and reset the range. Move inside overlapping coverage. Excluded sample positions remain empty. See [Separate display from measurement](docs/manual/lungdisplay.md).

### Why do the three slice numbers diverge during Sync?

Sync follows physical planes. Different origins and spacings give different counters. Check the master chain, checked views and parallel orientation. Use Crosshair for intersecting planes. See [Navigate unequal grids](docs/manual/lungscroll.md).

### Why did the lung results disappear when I changed the pair?

The workspace lists results for the current masked fusion. Restore its exact identity through Existing Fusion series. Making another pair with the same title does not transfer results. See [Reload a reviewed fusion](docs/manual/reusepair.md).

## Lung masks and sampling

### Do I need separate masks for the two sources?

Choose one segmentation on the reference. Tick the desired codes in Mask Volumes. The application maps membership onto each layer using the reviewed geometry. See [Mask both numerical layers](docs/manual/lungmask.md).

### Why is the lung mask displaced despite matching dimensions?

A different origin or orientation changes every physical correspondence. Inspect Offset against Thoracic for an example. Check the reference series and correct the source association before remasking. See [Reject a plausible wrong outline](docs/manual/lungerrors.md).

### Why did the masked image gain magnification?

Crop to selected region shortens the grid. Fit image enlarges the smaller extent on screen. Compare physical landmarks and spacing, then repeat without cropping if full dimensions are needed. See [Compare full and cropped grids](docs/manual/extentlung.md).

### Why do some voxels in the lung mask have no class?

Missing coverage, invalid background and nonfinite interpolation neighbours can exclude centres. Check source validity and compare the anatomical count with the two-class sum before computing a percentage. See [Explain a smaller denominator](docs/manual/coverage.md).

### Can the lung AI tab supply a bilateral mask?

The Lung AI Inference tab is a placeholder. No trained lung model is included. Create and review a mask or import a trusted prediction with its correct reference geometry. See [Choose and correct a mask](docs/manual/lungmethods.md).

## Threshold behaviour

### Why does the cutoff range differ from my colour limits?

The range comes from eligible values throughout the masked volume. Display endpoints can clip or saturate colours. Check scaling, chosen overlay and validity, then hover over the range endpoints. See [Choose an exact cutoff](docs/manual/lungcut.md).

### Which class receives a voxel at the cutoff?

An eligible sample equal to the cutoff receives Perfusion defect. Only a strictly higher value becomes Normal perfusion. In Signal exactly 504 samples equal 20. See [Trace a single comparison](docs/manual/ties.md).

### Why does the yellow overlay flash?

Preview alternates about every quarter second in the active view. The clear phase reveals the underlying image. Uncheck Preview to stop it. Use Segmentation generation to create persistent labels. See [Read a flashing preview](docs/manual/yellow.md).

### Why does the perfusion segmentation look empty?

Check that generation completed, the correct row and labels are visible and the slice intersects the region. Inspect both class counts. Missing valid coverage can prevent generation entirely. See [Create a two-class result](docs/manual/lungmake.md).

### Why is almost the entire region classified as defective?

A cutoff at the eligible maximum includes every eligible sample. Check the accepted number, source scale and overlay selection. Review the distribution before choosing another research setting. See [Explain jumps and plateaus](docs/manual/sweepplot.md).

## Quantitative sources and comparisons

### Why does the same cutoff behave differently on another map?

Rescaling, reconstruction, acquisition, sampling and anatomy can change the distribution. Verify units and a reference location. A common colour range does not harmonize numerical data. See [Track a value from storage to export](docs/manual/lungscale.md).

### Do negative values indicate excluded lung tissue?

Finite negatives can be real numerical samples. Check source semantics. Excluded masked positions use NaN. A measured zero can also count in the low class. See [Trace a single comparison](docs/manual/ties.md).

### Can I reuse a cutoff from a different iodine map?

Check the reconstruction, units, range and reference values first. Equal colours can represent different numbers. See [Verify a reconstructed iodine map](docs/manual/mapreview.md).

### Which voxels enter the quick defect percentage?

Quick counts the two identified classes on the selected committed map. Background and unrelated codes do not enter the sum. Manual edits can change this denominator. See [Reconstruct the displayed percentage](docs/manual/lungquick.md).

### How do I reconcile quick and detailed percentages?

Select the same result and both whole-volume class counts. Divide defect by their sum and multiply by 100. Compare after rounding to one decimal. A histogram sample count can differ from region size. See [Measure both classes independently](docs/manual/lungstats.md).

### What causes “No classified perfusion volume”?

Both class counts are zero. Restore a populated map or regenerate after checking valid coverage. With a populated normal class and an empty defect class the fraction is zero. See [Distinguish zero from unavailable](docs/manual/quickedge.md).

## Packages and independent results

### Why did a package change the percentage?

It changes defect membership and rebuilds normal within valid coverage. Review the ordered steps and original labels. Erased positions can return to the classified domain. See [Define the processing domain](docs/manual/lungops.md).

### Where did the small defect islands go?

Check Min. island, physical units, connectivity, erosion and opening. In planar mode a narrow cross-section can disappear independently. Compare with the untouched original. See [Test connected components](docs/manual/lungpieces.md).

### Why is there a new segmentation after processing?

Apply Package publishes an independent numbered result with its own labels. Select its parent to inspect the direct threshold result. Editing the recipe alone leaves existing outputs unchanged. See [Apply a saved package once](docs/manual/applylung.md).

### Why is my saved package unavailable or Apply disabled?

Check the local profile and package library status. Select a saved recipe and the original threshold result for this masked fusion. Check edit permission and the current slice requirements. See [Save a three-step recipe](docs/manual/recipe.md).

### Can I delete a result without deleting the original mask?

Delete Result is for an eligible independent POST PROCESS map. Verify its identity and dependencies. Confirmation removes that map and its labels irreversibly. Delete Package acts on the recipe. See [Keep the intended result selected](docs/manual/lunglist.md).

## Lung review and repeatability

### Why will a postprocessed lung result not open in 3D?

Check the selected map, source availability, temporary storage and exact startup error. Compare the parent and Open test scene. Verify desktop OpenGL 3.2 or newer. Keep the 2D results if rendering is unavailable. See [Check the derived scene against its parent](docs/manual/stageagain.md).

### How can I compare the original with POST PROCESS 1?

Use the same masked overlay, Whole volume and metrics. Run each result separately and check Details. Compare counts, means and the positions that changed. See [Compare original and processed maps](docs/manual/lungcompare.md).

### Why did the cutoff change when I reopened the study?

The live control can initialize to the eligible minimum. In the example it returned to −5 while the saved run used 20. Check the selected result and restore the recorded value before repeating. See [Save and test a reopened case](docs/manual/lungproject.md).

### Should I average the two lung percentages?

Use the sum of defect volumes divided by the combined classified volume for disjoint compatible regions. A simple mean gives both sides equal weight even if their volumes differ. See [Weight by classified volume](docs/manual/sideweight.md).

### How can I reproduce an earlier lung analysis?

Keep source checksums, scale, transform, selected labels, crop, eligible counts, exact cutoff, ordered package and edits. Reopen the project and compare complete exported codes before interpreting any change. See [Record enough to repeat the analysis](docs/manual/lungrecord.md).

## Batch intake and identity

### How do I associate an image and a mask with one case?

Choose both files together. Set the image role, set the mask to Segmentation only and select the image as Primary reference. Check for one proposed parent before Add ready. See [Attach two masks to one image](docs/manual/study7803.md).

### Why are cases missing after import?

Clear search and filters. Check pending proposals, ignored roles, unreadable sources and missing companion files. Only Ready proposals can be added. See [Diagnose a missing case or label](docs/manual/study9502.md).

### Why did the names fail to match?

A declared source takes priority. Otherwise residual filename tokens and physical compatibility matter. Signal and Prediction are distinct tokens. Set the reference explicitly. See [Predict which image will be suggested](docs/manual/study7702.md).

### Why do two rows look like duplicate cases?

Different originals can share a display name. Compare IDs and content. Registering the same original again in one project can fail even under another filename. See [Separate names from identities](docs/manual/study7704.md).

### Why is the mask on the wrong image?

A similar name and equal dimensions can describe different acquisitions. Verify the original study, role, landmarks and primary reference. Correct the association and create a new checkpoint. See [Detect a plausible but wrong association](docs/manual/study9501.md).

## Batch review and permissions

### Can I change case fields after importing cases?

An administrator can define fields for selected cases. Use Enter case value for observations. Used types, units and choices have restrictions. Preserve existing meaning. See [Define a field and enter case values](docs/manual/study8203.md).

### Why can I open a case but not save or assign it?

Check identity, project membership, case allocation and finalization. Inspection access does not imply editing rights. Assignment management requires administrative permission. See [Allocate cases to reviewers](docs/manual/study8401.md).

### What happens to unsaved work when I change cases?

Resolve the navigation prompt. Save committed changes to keep them, discard only deliberately, or cancel to continue. Confirm Saved before leaving. See [Open one case for detailed review](docs/manual/study8101.md).

### Why can I not mark this case Ready?

Check edit permission, current state, selected cases, unfinished tools and project requirements. Confirm the required coverage and completion review. See [Separate progress from approval](docs/manual/study8204.md).

### Why did Statistics include a hidden case?

Filtering changes visibility. Select all filtered adds checks to those already present. Clear filters, inspect the tree and confirm the count in Statistics. See [Choose a subset without hidden cases](docs/manual/study8201.md).

## Revisions and team handouts

### What is the difference between a reference snapshot and portable data?

A reference snapshot relies on existing storage and original files. A published portable version copies its selected content and required dependencies. A Draft is still a working selection. See [Keep a reference snapshot instead](docs/manual/study8304.md).

### Can I update a dataset without overwriting an earlier revision?

Clone the version. Remove outdated Draft members, add their reviewed current revisions and publish a new version. Preserve the earlier version. See [Publish, inspect and revise](docs/manual/study8303.md).

### Which permissions does a Reviewer have?

In a collaborative Batch project a Reviewer can read and export assigned cases, edit eligible ones and mark them Ready. Administrators control team membership and finalization. See [Allocate cases to reviewers](docs/manual/study8401.md).

### How do I handle a returned case that has changed?

Inspect the return revision, mask identity and field conflicts. Keep both versions when replacement would destroy evidence. Gather only reviewed choices. See [Gather only reviewed changes](docs/manual/study8403.md).

### Why does a registered reviewer still have a pending invitation?

Check the invitation address, verified identity and service. Use Refresh accounts while online. Registration alone does not establish an accepted allocation. See [Allocate cases to reviewers](docs/manual/study8401.md).

## Saved inputs and quantitative results

### Why does Batch require a saved checkpoint?

The job needs a stable case revision, verified originals and recorded label identities. A live preview cannot establish these inputs. See [Identify the checkpoint in a calculation](docs/manual/study8001.md).

### Why is my edited mask missing from the result?

An earlier result keeps its original inputs. Save and reopen Statistics to review the current labels. Starting a new job can first save an active case. Retry keeps the earlier plan. See [Observe the save boundary](docs/manual/study8003.md).

### Why is an image channel unavailable?

Check the saved role on every selected case. A channel present somewhere in the list can still be missing from one case. Restrict the cohort or correct registration. See [Decide which channel supplies the values](docs/manual/study7903.md).

### Why is a selected metric unavailable in Batch?

Check scope, coverage, calibration and source type. Whole-volume dimensions are unavailable on a single slice. Clinical quantities need suitable evidence. See [Relate Batch to individual Statistics](docs/manual/study8604.md).

### Why do equal slice numbers give different results?

The numbers address each mask’s native grid. Compare origin, spacing, orientation and extent. An out-of-range request can fail while a valid empty slice can return a count of zero. See [Separate an empty slice from an error](docs/manual/study8704.md).

## Comparison and boundary questions

### Why can Dice and Surface Dice disagree?

Dice counts shared positive positions. Surface Dice weights exposed faces whose centres fall within the chosen physical tolerance. Different spacing changes the physical comparison. See [Reconstruct the physical distances](docs/manual/study9202.md).

### Why does increasing the tolerance change Surface Dice?

More area can fall inside the inclusive distance limit. Check each pair’s effective tolerance. A fixed override replaces the run setting. See [Repeat at five tolerances](docs/manual/study9203.md).

### Why are some comparison labels missing?

Unique normalized names can be suggested. Equivalent names such as Core and Focus may need a manual pair. Confirm the actual label exists on both sides. See [Evaluate suggested pairs critically](docs/manual/study9002.md).

### Why does an empty mask give an undefined score?

Precision needs predicted positives. Recall needs reference positives. Surface scores need both surfaces. A genuine both-empty pair has its own Dice and IoU convention. See [Compare empty and missing labels](docs/manual/study9301.md).

### Why does pooled Dice differ from mean Dice?

The macro calculation gives each eligible case equal weight. Pooling sums TP, FP and FN first. Larger foregrounds can dominate that ratio. See [Pool counts or give each case one vote?](docs/manual/study9304.md).

## Jobs, exports and prediction studies

### How can I retry a partial batch run?

Restore exact original inputs, reopen the same project and select the job. Resume / retry verifies completed cases and continues eligible work. Changed checkpoints need a new job. See [Restore a failed case and retry](docs/manual/study9403.md).

### Can I calculate statistics on accepted predictions?

Yes. In the manager use Statistics on accepted predictions. Check both map choices and pair the labels. For external masks select Segmentation comparison manually. See [Choose accepted or external predictions](docs/manual/study9903.md).

### Why did the job stop?

Read Case status and Reason. Cancellation, changed checkpoints, inaccessible storage and missing originals have different remedies. Preserve successful results before further changes. See [Watch the saved-case calculation](docs/manual/study9401.md).

### How do I reopen previous batch results?

Open the original project and Statistics. Use the job selector below the calculation controls. Check the timestamp, type and checkpoint before exporting. See [Reopen the result you intended](docs/manual/study9601.md).

### Why is a metric missing from my exported tables?

Confirm that it was calculated, reported and selected for export. Check the relevant table and row status. Export cannot add a missing calculation. See [Control layout, identifiers and presets](docs/manual/study9703.md).

## Repeating a cohort analysis

### How do I export one combined Excel workbook?

Choose the recorded quantitative run, Excel workbook and One combined file. Check tables and names before Export run. For comparison choose the workbook filter directly. See [Save one Excel workbook](docs/manual/study9701.md).

### How do I prepare a dataset for AI evaluation?

Verify independent subjects, roles, reference maps and geometry. Publish reviewed content for an experiment or compare saved external predictions directly in Batch. See [Hand a reviewed cohort to AI Experiment](docs/manual/study9901.md).

### How do I reproduce an earlier batch analysis?

Match case and checkpoint identities, then reuse compatible saved settings. Reconstruct comparison groups and tolerances from the retained configuration. Compare exported values before rounding. See [Reopen a saved analysis](docs/manual/study10101.md).

### Why can a successful calculation contain a blank value?

The job saved a result, but a specific measure lacked a denominator, surface or calibrated quantity. Keep the corresponding reason with the blank cell. See [Trace an unavailable result](docs/manual/study9302.md).

### Can Batch calculate a baseline-to-follow-up difference?

Measure each examination consistently. Pair exported rows externally using a verified subject and visit key. Keep independent calculations separate from recorded fields. See [Pair independent examinations](docs/manual/study10002.md).

## Starting a Batch project

### Where do RefA and TestA belong?

Choose the files together, assign Image and Segmentation, then select that image as the mask’s reference. Preview the proposal and verify the case count before adding it. For practice A, both RefA and TestA belong to SignalA. See [Build one proposal from three files](docs/manual/blockadd.md).

### Should I add the entire tutorial directory?

Start with the three NIfTI files in Blocks/A. Leave the label sidecars beside them. A recursive scan of the full tree mixes other exercises, deliberate errors and duplicate targets. See [Read the practice files before import](docs/manual/blockfiles.md).

### Can I add a required channel later?

The template’s required channels and target labels are fixed once cases are registered. For the two-source exercise start a separate project with first and second in the required order. See [Create the project and its channel template](docs/manual/blocknew.md).

### Why are two images refused as one case?

Register a reviewed fusion of the two originals. In Channels use the simulated CT First as reference and Second as scalar overlay. Assign the roles by filename. For unrelated images use independent cases. See [Bind two original images to one case](docs/manual/blockchannels.md).

### Does Ready in proposal review mean the case is approved?

It means the proposal can be added. Check the added count and the saved case tree. Case review and approval take place separately after registration. See [Add ready proposals and recover partial imports](docs/manual/blockcommit.md).

## Selections, fields and revisions

### How can I avoid changing a field on the wrong group?

An Administrator can define case fields for selected cases and enter their values separately. Check which parents are ticked before a bulk edit. A new saved field value can change the checkpoint used by later jobs. See [Define a field and record one value per case](docs/manual/blockfields.md).

### Can I hide the manager to save a revision?

Save to retain changes in the Batch project. Discard abandons the current edits. Cancel keeps you in the case. Hide alone does not save. If writing fails, resolve the error before leaving the working copy. See [Leave a case without losing work](docs/manual/blocksave.md).

### Why are more cases selected than I can see?

A filter can conceal earlier checks. Clear search and filters, inspect the full selection and reset unintended checks. Distinguish Select all filtered from Select entire batch. See [Filter cases without losing earlier checks](docs/manual/blockfind.md).

### Can I add a blank label to several masks at once?

Choose the intended cases and Add blank label. Confirm an existing or new segmentation destination for each. Check the reference image and the resulting label before drawing. See [Add and edit saved labels across cases](docs/manual/blocklabels.md).

### Does moving a case change its identity?

Ordering changes the review sequence. Save order to retain the new sequence. Use case IDs and checkpoint evidence to match results across exports. Row numbers can change. See [Distinguish case identity from review order](docs/manual/blockorder.md).

## Review and geometry

### What should I check before marking a selection Ready?

Save pending work and inspect the current state, assigned permissions and coverage requirement. Check the whole selection for incompatible cases. Confirm only after reviewing the actual saved revision. See [Submit the exact revision for review](docs/manual/blockapproval.md).

### Does Return to Saved recover an earlier segmentation?

It changes the review decision on the current checkpoint. Inspect the revision and its review history before continuing. It does not retrieve voxels from an older drawing. See [Submit the exact revision for review](docs/manual/blockapproval.md).

### What does a clean geometry audit establish?

It establishes the recorded spatial relationship for the audited inputs. Inspect target identity, laterality, coverage and visible alignment as well. A plausible grid can still contain the wrong mask. See [Audit saved image and mask relationships](docs/manual/blockqc.md).

### Can I repair every flagged association automatically?

Only eligible high-confidence corrections are offered. Inspect each proposal, preserve earlier evidence and rerun the audit. Resolve an incorrect source or ambiguous frame explicitly before measuring it. See [Decide whether a repair is justified](docs/manual/blockrepair.md).

### Why does Displaced look wrong with the right dimensions?

Its origin was deliberately shifted. Compare physical coordinates and the proposed reference. Keep this challenge separate from A. Matching the array sizes cannot establish alignment. See [Resolve an ambiguous role or displaced grid](docs/manual/blockambiguous.md).

## Datasets and portable projects

### Which copy will let a colleague continue editing?

A reference snapshot depends on its existing sources. A portable Dataset carries selected material for reuse. A portable Batch project is the choice for an independent editable project with its working records. See [Use a reference snapshot with its sources](docs/manual/blocksnapshot.md).

### Can I exclude C from v2 while keeping it in v1?

Clone the published version into a Draft. Revise membership and publish a new version. In the exercise, v1 keeps A, B and C while v2 contains A and B. Reopen each version to check. See [Create v2 while keeping v1 reproducible](docs/manual/blockclone.md).

### Why can I not publish just one checked label?

A segmentation is selected as a complete map. Include the map and its image dependencies. Whole-case selection is useful when ROI or measurement evidence needs its full context. See [Choose exactly what to carry forward](docs/manual/blockselect.md).

### Does Ready turn an AI result into a reference?

Review state and scientific target role are separate. Check the source of each annotation and any correction history. Preserve prediction provenance and choose an eligible target role. See [Name the Dataset and review target roles](docs/manual/blockroles.md).

### What if a Draft points to an earlier case?

Decide which revision belongs in the study. For a refreshed selection, remove the old entry from the Draft and add the reviewed current case. Check dependencies before publishing. See [Resolve a publication failure](docs/manual/blockversions.md).

### Will my portable project contain the saved cohort summaries?

Export each required comparison from the original project before moving it. In this build the portable copy can contain the job records without the retained cohort snapshots. Keep the original and the comparison CSV ZIP with its mapping and settings. See [Verify an imported copy and preserve results](docs/manual/blockmove.md).

## Quantitative plans and presets

### Why is Run selected cases disabled in Statistics?

Check that every selected case resolves to at least one saved region and that a source role is checked. Expand ambiguous cases and choose the intended map and label explicitly. See [Select the intended region in each case](docs/manual/blockregions.md).

### How do I measure the same mask on two images?

Register the reviewed pair, check both source roles and select one region. Compare the two source rows separately. In Channels, Block has means 516.5 and 1,033 with the same physical volume. See [Match source roles across the cohort](docs/manual/blocksource.md).

### Does a calculation preset select the same masks in another study?

It carries reusable choices without the original per-case bindings. Review the current tree, ordered channel roles and range settings. Select the intended masks and labels for the new cohort. See [Save and reopen a calculation preset](docs/manual/blockpreset.md).

### Why can I not load a previous run’s case selections?

The case order, saved revisions, segmentation identities, values or names may have changed. Reopen current inputs and create a fresh plan. Comparison pair choices require a separate comparison. See [Choose between palette and saved run settings](docs/manual/blockreuse.md).

### Why do slices 7 and 8 have no mean in B and C?

Those planes exist but contain no reference Block. Preserve the empty-region reason. Combining plane means requires finite counts as weights. Inserting zero would halve B’s mean. See [Read one stack and its individual slices](docs/manual/blockstack.md).

## Units and quantitative interpretation

### Why is the reference volume 640 when I counted 320 voxels?

A practice voxel measures 1 × 1 × 2 mm. Multiply 320 positions by 2 mm³ to get 640 mm³ or 0.640 mL. A slice uses physical pixel area instead. See [Verify the whole-volume results](docs/manual/blockwhole.md).

### Can two image channels have different finite counts?

Yes. Their coverage and value validity can differ. Check the source binding, uncovered positions and excluded samples before comparing the two means. See [Reconcile positions, coverage and values](docs/manual/blockcoverage.md).

### Why does a range of 100 to 120 leave the mean unchanged?

The ordinary mean still describes the full region. Read Filtered mean for the qualifying subset. For A, 162 samples qualify and their mean is approximately 110.32716. See [Add a filtered result without changing the mask](docs/manual/blockfilter.md).

### Does a percentage of SUVmax change the reported SUVmax?

It changes the selected uptake volume and its product. A relative threshold is recalculated from each eligible region’s SUVmax. Check calibration and tracer requirements separately. See [Define the uptake-volume rule](docs/manual/blockpet.md).

### Why did entropy change with the same mask?

Check the recorded bins, source, edges and range. Combining or splitting bins changes the probabilities. A finer recorded histogram requires a new calculation. See [Record the histogram once per run](docs/manual/blockbins.md).

## Matching segmentation labels

### Can I compare label 1 with label 7?

Yes. Establish that both represent the intended target and choose them explicitly. A unique name suggestion still needs review. Equal integers alone cannot establish meaning. See [Confirm the proposed label matches](docs/manual/blockmapping.md).

### Why is the Block average missing case C?

In C the test label is Focus. Add Block 1 to Focus 7 and type Block as the cohort group in every case. Otherwise the default pair names can split the study. See [Handle the renamed target in C](docs/manual/blockfocus.md).

### Can one label be reused in two pairs?

Yes, for distinct comparisons. Remove duplicate pairs and assign different groups to different questions within a case. One case can contribute only once to a given group. See [Check every pair before calculating](docs/manual/blockgroup.md).

### Does swapping the two masks preserve every measurement?

On identical grids the swap interchanges FP and FN and exchanges precision and recall. On differing grids the overlap lattice changes too. Record the intended reference and keep the direction consistent. See [Understand which voxels are compared](docs/manual/blocklattice.md).

### Why is a double-empty Dice of 1 absent from the mean?

The pair records empty agreement. The foreground macro Dice and IoU exclude it and report that exclusion. Empty surfaces cannot supply a valid distance. See [Interpret empty labels and missing results](docs/manual/blockempty.md).

## Surface and cohort results

### Where is average surface distance or ASD?

This build reports HD100, pooled HD95 and Surface Dice. It does not calculate ASD or ASSD. Neither Hausdorff value can be converted into a mean of the underlying distances. See [Read HD100 and HD95 and check ASD availability](docs/manual/blockhd.md).

### How can Surface Dice be 1 when Dice is 0.8?

At 2 mm all exposed face centres in A meet the tolerance. The masks still differ by two columns. Report the tolerance, overlap and relevant volumes together. See [Explain a perfect Surface Dice with imperfect overlap](docs/manual/blocksurface.md).

### Why is overlap available while HD95 is missing?

Check for an absent surface or a resource limit during face generation or distance search. Keep valid overlap values and retain the recorded reason for the missing boundary measure. See [Investigate unavailable boundary measurements](docs/manual/blocklimits.md).

### Why do macro and micro Dice differ?

Macro averages eligible case ratios. Micro adds valid TP, FP and FN before dividing. Larger regions contribute more voxels to the pool. The practice values are 0.822222 and 0.8125. See [Pool voxel counts before dividing](docs/manual/blockmicro.md).

### Why did Surface Dice produce two summary rows?

An override can split one group by effective tolerance. Check both row counts and the saved pair mapping. A one-case stratum has no sample SD. See [Account for every case behind a summary](docs/manual/blockexclusions.md).

## Job recovery and export

### Do I need to repeat every successful case after an interruption?

Select the saved job and choose Resume / retry with the original software and inputs. Completed results are checked and retained. Review failed, changed and pending rows before reporting completion. See [Resume after cancellation](docs/manual/blockresume.md).

### Why did editing Score block a retry?

Saving the field created a new case revision. The older job requires the exact recorded checkpoint. Start a new calculation for the revised case set and preserve the original record. See [Choose when to start a new job](docs/manual/blockchanged.md).

### Which file contains the plane numbers?

With native slice results and Per-slice enabled, open per_slice.csv. Use Native axis and Slice (1-based). The same observations can appear in the long table, so avoid counting them twice. See [Locate measurements and provenance in the ZIP](docs/manual/blocktables.md).

### Does clearing names anonymize my export?

Identifiers, provenance and other metadata can remain. Review the exported content and the transfer requirements even when optional display columns are omitted. See [Export separate files with fewer columns](docs/manual/blockprofile.md).

### Does native export resample every mask onto the image?

Each mask retains its native grid. Read the case manifest and coordinate links, then verify the physical relationship. Use the binary option only if you also need individual label files. See [Export native images and masks by case](docs/manual/blocknative.md).

## Reviewers and returned assignments

### Why can a reviewer still see a Finalized case?

Review the account, role, assignment and Finalized state. An assigned Reviewer can read a Finalized case. Allocation changes and final approval require administrative access. See [Decide who can work on a case](docs/manual/blockteam.md).

### Can a Reviewer export the cases I assigned?

An assigned Reviewer can read and export the assigned case and can edit or mark it Ready while it is not Finalized. The Administrator manages membership and allocation. See [Decide who can work on a case](docs/manual/blockteam.md).

### How do I check whether a handout has been linked?

Registration and project acceptance are tracked separately. Refresh accounts to check registration. For a pending handout, a verified return and an included case can complete the link. See [Distinguish registration from invitation acceptance](docs/manual/blockinvite.md).

### Why is my assignment case greyed out in Prepare Return?

Save Reviewer work and mark the case Ready. Saved alone is insufficient. Verify the case is still Ready after any later edits. Return selection applies to whole cases. See [Prepare a compact return of Ready cases](docs/manual/blockreturn.md).

### Should I gather every case if one identity is uncertain?

Reopen the validated return against the current project. Check revision and source evidence, resolve competing fields and decide whether to update or keep both segmentations. Skip the whole case if its identity is unresolved. See [Resolve a changed field or repeated return](docs/manual/blockconflict.md).

## Predictions in a Batch project

### Can I use the Signal study as CT input for a model?

No. Signal has arbitrary values. Use an independently verified CT/HU channel for every case and review the exact installed model or workflow. The manual exercise needs no trained model. See [Review an eligible model and CT channel](docs/manual/blockinfer.md).

### Why does inference ask for a new review?

Changing the model, workflow, device or channel invalidates the setup review. Resuming also checks the saved software, runtime and model evidence. Review a new configuration separately. See [Inspect the setup and resume eligible cases](docs/manual/blocktrust.md).

### Why is a completed prediction missing from the saved case?

An awaiting-review output is still pending. Inspect every output and its coverage, then accept the reviewed set to create a new prediction checkpoint. Existing annotations remain. See [Inspect every output before acceptance](docs/manual/blockprediction.md).

### Which Statistics entry compares an accepted output?

Yes. Use Statistics in the Batch manager. Choose the accepted mask explicitly for quantitative work or open Statistics on accepted predictions to review comparison pairs. Check current revisions and label identity before running. See [Measure accepted predictions from the manager](docs/manual/blockpredstats.md).

## Starting with local AI

### Does PiriView include pretrained AI models?

No. A configured engine supplies the software. Train on authorized examples or obtain a compatible package from a trusted source. See [From an image to a proposed mask](docs/manual/aistart.md).

### Can I use PiriView without AI functionality?

Yes. Load images, create manual annotations, measure them and manage saved cases without installing a framework. See [Choose the right AI window](docs/manual/aichoice.md).

### Can I use AI without an account?

Yes for local work. Choose the local workspace. Shared assignment and collaboration operations have separate identity and permission requirements. See [Trace the local data flow](docs/manual/ailocal.md).

### Are medical images uploaded to external servers for inference?

The documented local worker processes the source on the computer. No hosted prediction service is required. Review any network storage, synchronization and third-party software separately. See [Trace the local data flow](docs/manual/ailocal.md).

### When must I be online to install an engine?

The managed installation downloads framework dependencies. Ordinary local work with a prepared environment and local files does not need those downloads. Arrange a trusted complete environment ahead of offline work. See [Install the managed environment](docs/manual/aiinstall.md).

## Environment choices

### Can I use PiriView without installing Python separately?

The packaged Windows desktop supplies its runtime. Its managed installation can create an independent engine environment. Source launches and external environment registration have different prerequisites. See [Install the managed environment](docs/manual/aiinstall.md).

### Do I need Anaconda?

No. The managed route creates its own environment. An existing compatible Conda environment is one possible external source. See [Register a trusted environment](docs/manual/aiexternal.md).

### How do I install nnU-Net for PiriView?

Open AI Engines, select Local nnU-Net, check Advanced and choose the CPU or CUDA variant. Use Install and read the resulting status. No weights are installed with the framework. See [Install the managed environment](docs/manual/aiinstall.md).

### Where are AI engines installed?

The default managed destination is ai/engines/local_nnunet beneath application configuration storage. A custom installation or registered external interpreter can be elsewhere. Check Details. See [Find the records that belong together](docs/manual/aifiles.md).

### Can I use a compatible engine I installed separately?

Use Add existing installation and choose the trusted environment root. The interpreter, packages and command entry points must belong together. See [Register a trusted environment](docs/manual/aiexternal.md).

## Maintaining a usable engine

### Will unregistering an engine delete an external environment?

No. Unregistering leaves the external installation in place. Removing a managed installation can delete its environment. Confirm ownership and path first. See [Read the installation record and recover](docs/manual/ailogs.md).

### How do I recover from a partial installation?

Read the first failure in installation.log. Protect research files, let the installer stop, then remove the incomplete managed environment where appropriate. Correct the cause and use a clean destination. See [Read the installation record and recover](docs/manual/ailogs.md).

### What happens to my models when PiriView is updated?

Managed model copies, exports and experiment trees live separately from desktop program files. Back them up before updates. Recheck profile, runtime and adapter compatibility afterward. See [Move an experiment without losing meaning](docs/manual/aicontinue.md).

### What happens when an AI environment is removed?

Its dependent jobs lose that execution environment. Separately stored models and Datasets do not include a replacement framework. Prepare a compatible engine again. See [Locate the first failed step](docs/manual/aihelpstart.md).

## CPU and CUDA decisions

### Do I need an NVIDIA GPU for local predictions?

No. Select CPU for a compatible deployment with a qualified CPU runtime. Check host memory for preparation, score accumulation and restoration. See [Install and work without an NVIDIA GPU](docs/manual/aicpu.md).

### Can I train models without a GPU?

The local provider supports qualified CPU training. It can take substantial time and host memory. Choose CPU explicitly in Training Setup and retain the resolved plan. See [Install and work without an NVIDIA GPU](docs/manual/aicpu.md).

### Why does an engine pass a CPU check but fail GPU discovery?

CPU operation does not require the NVIDIA driver or a CUDA-enabled PyTorch build. Check the package variant, driver and visible devices for the selected interpreter. See [Install CUDA and select one device](docs/manual/aicuda.md).

### CUDA is available. Why can a job still exceed GPU memory?

Device discovery only establishes that the framework can see a device. A training patch, its feature maps and the other items in the batch still have to fit. Release competing work and inspect the planned [memory demand](docs/manual/aihelpmemory.md). See [Separate the driver, runtime and toolkit](docs/manual/aipackages.md).

### Why is system memory important during GPU prediction?

The worker uses CPU accumulation. Decoded data, planned grids and score arrays can occupy much more space than the compressed input. See [Resolve device and storage failures](docs/manual/aihelpmemory.md).

## Preparing trustworthy training data

### Can I train using multiple image modalities?

The training task can bind several aligned image channels in a consistent order. The current bounded prediction adapter requires one scalar input. Plan deployment compatibility before investing in a fit. See [Assign two channels without changing their meaning](docs/manual/aimulti.md).

### Can I change input channel order without remapping cases?

Do not assume equivalence. Recheck the selected roles and order in every case, regenerate affected inputs and retain the original mapping for the old model. See [Assign two channels without changing their meaning](docs/manual/aimulti.md).

### Can I use incomplete segmentations?

Unmarked voxels can be learned as background. Complete the intended annotation, exclude the case or design an eligible selected-plane task with complete labels on the sampled planes. See [Define foreground and background](docs/manual/ailabels.md).

### Why are some cases excluded from training?

Inspect coverage, geometry, target availability, duplicate content and required image roles. Correct the source before publishing a replacement snapshot. See [Recognize unusable training cases](docs/manual/aiexclusions.md).

### How many training cases do I need?

There is no universal scientific minimum. Design for independent subjects, rare structures, variation, label quality and adequate assessment. The small teaching cohort is a workflow exercise. See [Protect identity and balance rare classes](docs/manual/aileak.md).

## Splitting and preparing cases

### What is a fold?

In K-fold cross-validation one group supplies validation while the remaining groups supply training for that fit. Rotate the withheld group. Keep the final test cohort separate throughout. See [Separate development and independent testing](docs/manual/aisplit.md).

### How can I keep related cases out of different partitions?

Assign a consistent patient or group identity. Inspect every tab so related examinations never cross training and validation in the same fit. See [Edit, regenerate or use one split](docs/manual/aieditfold.md).

### When must I reprocess a dataset?

Reassess preparation after changes to snapshot identity, channel or class mappings, slice representation, configuration, normalization or plans. Use the displayed compatibility state. See [Reuse preparation or request another revision](docs/manual/aireuse.md).

### Can I change preprocessing after all folds have run?

A different representation defines different inputs. Preserve the completed experiment and create a separate configuration. Earlier results still describe their original preparation. See [Reuse preparation or request another revision](docs/manual/aireuse.md).

### How are selected slices represented for training?

Text fields hold structured metadata bound to the source case and geometry. Assign cases before extraction. Samples inherit that membership and require a consistent axis. See [Select specific training planes](docs/manual/aislices.md).

## Settings and augmentation

### What must be saved before I can start training?

Save the task, partition, training choices and recipe. Check the engine, prepared representation and eligible fold selection. Save and start can commit eligible outstanding edits. See [Read the readiness panel](docs/manual/airun.md).

### Which settings are controlled by the engine plan?

Planning determines the representation, spacing, patch and network details and proposes a batch. The trainer controls optimization, sampling and checkpoint cadence. See [Recognize framework-owned parameters](docs/manual/aifixed.md).

### Does the same transform apply to images and labels?

Spatial changes must preserve their correspondence, using appropriate handling for discrete labels. Image noise and intensity adjustments do not change class identities. See [See what must move with the target](docs/manual/aishowaug.md).

### How do I reproduce a saved augmentation recipe?

Retain the saved experiment snapshot, order, enabled flags, ranges, probabilities, seed policy, trainer and versions. A preset name alone does not capture later edits. See [Edit and preserve a recipe](docs/manual/airecipe.md).

### How do I keep intensity transforms from altering target labels?

Assign the reference as a segmentation Target. Use the supported intensity operations on image inputs. Never supply class codes as an image intensity channel. See [Choose a training-time policy](docs/manual/aiaug.md).

## Recovery and checkpoints

### Can I resume after cancelling one fold?

Yes if the attempt has a verified compatible checkpoint and Resume is enabled. Select the affected row explicitly. Otherwise retain its history and decide whether to restart. See [Recover a stopped attempt](docs/manual/airesume.md).

### When does a changed setting require a restart?

A change that breaks compatibility with the saved attempt prevents continuation. Preserve the run and configure a separate fit for a new plan, task or training design. See [Move an experiment without losing meaning](docs/manual/aicontinue.md).

### Which checkpoint should I select?

Experiment deployment uses final checkpoints. For external research imports examine final, best or latest deliberately. Latest may represent only partial training. See [Distinguish three checkpoint files](docs/manual/aickeep.md).

### Can I continue training an imported model?

Registration supplies a predictor. Resume depends on an eligible owned training attempt. There is no general fine-tuning action for an imported model here. See [Move an experiment without losing meaning](docs/manual/aicontinue.md).

### Does the fold mean describe the deployed ensemble?

No. It summarizes available completed-fold evidence with equal fold weights. The deployed predictor requires its own prespecified independent evaluation. See [Read the Results table](docs/manual/airesults.md).

## Registering and transferring models

### Where are trained models stored?

Training attempts live in experiment output storage. AI Models keeps a managed copy under the profile’s AI storage. Portable exports go to your chosen folders. See [Find the records that belong together](docs/manual/aifiles.md).

### Which folds can I include in a portable model?

Select the complete planned set, an explicit completed subset or one completed fold. Each selected final checkpoint must be present, compatible and owned by the fit. See [Choose the exact fold set](docs/manual/aideploy.md).

### Does Save Model also register it for local inference?

No. Save Model creates a portable package. Use Add to AI Models for a separate installation. See [Register a completed model](docs/manual/airegister.md).

### How do I export a model?

Review deployment and Complete registry, then choose Save Model in Models. For an authored package use Export package folder. A metadata-only JSON does not copy weights. See [Save trained weights for inference](docs/manual/aiexport.md).

### Can I transfer a model from a GPU computer to a CPU computer?

Yes for a compatible deployment. Move the entire folder, import it, prepare the destination CPU runtime and select CPU. Retain the original experiment separately. See [Move from a CUDA host to CPU](docs/manual/aitransfer.md).

## External models and trust

### Can I import a standard external nnU-Net directory?

Use Import folder for supported v2 results containing original plans, dataset metadata and numbered fold checkpoints. Review the configuration and select the intended files. See [Recognize an external result directory](docs/manual/aiimporttree.md).

### What should I verify before allowing a model to load?

Establish the provider, permission, exact files, intended use and input assumptions. Review the actual stage, digest and device. Checkpoint loading can execute code. See [Separate integrity, loading and research use](docs/manual/aidetail.md).

### Why can a registered model still be unavailable for inference?

A draft, missing runtime, disabled version, incomplete artifacts, incompatible architecture or unsupported channel contract can prevent execution. Inspect the selected version’s details. See [Resolve a format mismatch honestly](docs/manual/aiexlimits.md).

### Does importing a model mean that it is safe to execute?

No. Import and integrity inspection do not establish trust, clinical suitability or scientific performance. Decline loading when provenance is uncertain. See [Import an intact PiriView package](docs/manual/aiimport.md).

## Connecting models

### How do I create a pipeline?

Create a single-stage workflow for one installed component. For multiple stages use Import workflow JSON with explicit compatible connections and exact installed versions. See [Begin with a one-component workflow](docs/manual/aicreate.md).

### Does a workflow JSON contain the trained weights?

No. Transfer all required model packages and parent revisions independently. The workflow describes dependencies and settings. See [Transfer a revision and repeat it in Batch](docs/manual/aishare.md).

### Can I chain predictions from different registered models?

Yes within the supported operations. A locator mask can guide selection of the original plane for a second network. Arbitrary labelmap-to-image conversion is unavailable. See [Wire the locator to a second model](docs/manual/aiedges.md).

### Can two independent models use the same image?

Yes if both accept the same declared original CT input. Give each output a distinct name. The executor processes the ready stages in sequence. See [Send one CT to independent models](docs/manual/aiparallel.md).

### Can I restart a pipeline at the failed step?

There is no mid-workflow restart. Resolve the cause and rerun the reviewed workflow. Batch recovery can retry a case. See [Recover from a failed stage](docs/manual/aibroken.md).

## Reviewing and measuring predictions

### How do I reject an incorrect prediction?

Use Cancel / discard for a pending viewer result. In Batch use Reject pending case. Keep pending if the review is incomplete. See [Inspect every proposed output](docs/manual/aipending.md).

### What happens when I cancel a running prediction?

Cancellation requests a stop. Wait for the worker to settle. Unaccepted outputs are not a saved segmentation. Previously accepted annotations are separate. See [Review the request and start](docs/manual/aiconsent.md).

### How do I correct an AI-generated segmentation?

Preserve the raw proposal. Edit a working copy using Brush, Eraser, Elements or justified postprocessing. Save the correction separately and document the intervention. See [Correct a copy and retain the original](docs/manual/aiedit.md).

### Can I process multiple cases automatically?

Yes. Map a common CT channel and run a reviewed setup across eligible saved cases. Review and accept the outputs separately for each case. See [Set up a saved collection](docs/manual/aibatch.md).

### How do I compare multiple models and evaluate segmentation accuracy?

Use matched, independently referenced cases, consistent label groups and a fixed metric plan. Compare each predictor against the same reference. Include boundary measures and account for failures. See [Match subjects, visits and labels](docs/manual/aieval.md).
## Reading and practising offline

### Why are there several exercises numbered 1?

The number belongs to a series. Choose the series first, then the lesson range. For example, AI 1 and Viewer 1 start with different files. Keep the same case for a continuation. See [Tutorial catalogue](docs/reference/lessons.md).

### Should I unzip every .nii.gz after extracting the archive?

Extract the outer ZIP once. Leave each volume compressed and keep matching label files alongside it. Use 00-Start.html to locate the relevant folder. See [Choose the right tutorial files](docs/reference/kit.md).

### Why did a shortcut work in the previous window?

A text field, a results table and an image can accept the same key differently. Finish any text entry and check the active tool and focused view before repeating an action. See [When the same gesture changes meaning](docs/reference/keyfocus.md).

### Where do I start when I do not know the name of the tool?

Choose the point where work stopped. For example, a missing contour after import needs a source and geometry check. A missing object only in a scene needs a visibility check. See [Where did the workflow stop?](docs/reference/problems.md).

## Preferences and the active view

### Why did Cancel leave my new colours in place?

Apply commits the current choices. Cancel drops only subsequent edits. Reopen Display, select the previous swatches and apply again. See [158.1   Set the theme and locator colours](docs/manual/prefdisplay.md).

### Must I redraw a path that looks coarse during a drag?

Stop moving and inspect the settled CPR first. Fast policies can reduce sampling temporarily. If a gap persists, compare the path on the original images before editing. See [158.2   Choose interactive CPR quality](docs/manual/prefspeed.md).

### Why does copying a value give fewer digits than exporting it?

The clipboard follows Result decimal places. For calculations export the original table. Increasing the displayed digits cannot improve acquisition precision. See [158.4   Select new Statistics defaults](docs/manual/prefstats.md).

### Will Undo recover an overwritten file?

No. The focused editor controls undo. Recover from a separate saved copy. Use a new destination before replacing any file that you may need again. See [157.3   Edit, copy and undo in context](docs/manual/focusguide.md).

## Protecting projects across sessions

### Will the window always ask before I lose a change?

Save explicitly after committing edits. The standalone prompt for vascular changes is specific to that workflow. Check the saved location before leaving, even when no prompt appears. See [159.2   Create, duplicate and close a project](docs/manual/projectcopy.md).

### Is Save Project As a self-contained backup?

The two projects can still depend on the same images. Keep the referenced files, sidecars and directory structure. A screenshot or a table alone cannot restore the case. See [159.1   Choose what to save](docs/manual/saveguide.md).

### Why is Work offline missing when I want to sign in?

That choice depends on an eligible previous verification on this installation. The local workspace remains available separately. To use a protected identity, contact the configured service operator. See [160.2   Use an independently configured account](docs/manual/signin.md).

### Can I recreate local ownership with the same display name?

No. Preserve the original local identity privately alongside a separate project backup. Do not send profile secrets with a reviewer assignment. Signing in does not synchronise the project files. See [160.3   Protect access through a computer change](docs/manual/profilebackup.md).
