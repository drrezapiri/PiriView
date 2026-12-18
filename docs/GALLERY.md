# Feature gallery

Explore the same synthetic cases used in the [User Manual](USER_GUIDE.md). Select a screenshot to inspect it at full size. Some captures show a single control or result table. Numbered callouts correspond to the linked lessons.

[Viewer](#viewer) · [Segmentation and statistics](#segmentation-and-statistics) · [3D and video](#3d-and-video) · [Specialized workspaces](#specialized-workspaces) · [Batch](#batch) · [AI](#ai) · [Help](#help)

## Viewer

### [Standard Viewer](manual/interface.md)

Find the active series, the selected cell and the palette that controls it.

[![The Standard Viewer with the series list, axial image and tools palette](assets/manual/overview.png)](assets/manual/overview.png)

### [Synchronized viewports](manual/linked.md)

At the same physical position the two stacks show different slice numbers.

[![Two linked synthetic image stacks with different slice spacing](assets/manual/linked.png)](assets/manual/linked.png)

### [Multiplanar reconstruction](manual/planes.md)

Follow one landmark through the three planes.

[![Crossing locator lines on axial, sagittal and coronal images](assets/manual/mpr.png)](assets/manual/mpr.png)

### [Oblique reconstruction](manual/oblique.md)

Check orientation in the other previews before applying a reconstruction.

[![Three tilted planes and settings for the highlighted stack](assets/manual/oblique.png)](assets/manual/oblique.png)

### [PET and CT fusion](manual/petpair.md)

Inspect alignment before judging a colored focus. The two sources have different sampling grids.

[![Synthetic tracer foci over a grayscale CT with fusion controls](assets/manual/petct-view.png)](assets/manual/petct-view.png)

## Segmentation and statistics

### [Manual editing](manual/paint.md)

The turquoise stroke has its own parent segmentation. The original Regions labels remain separate.

[![A brush stroke inside the posterior oval alongside existing colored labels](assets/manual/paint.png)](assets/manual/paint.png)

### [Thresholding](manual/rangecheck.md)

Check the estimated change count before applying the range.

[![Two threshold settings with different eligible voxel counts](assets/manual/rangecontrol.png)](assets/manual/rangecontrol.png)

### [Seeded growth](manual/seedplane.md)

A seed selects a connected region. Intensity alone would not separate these objects.

[![One connected component highlighted while a separate component of the same intensity stays gray](assets/manual/seedflat.png)](assets/manual/seedflat.png)

### [Smart Seeded 3D](manual/smartcontrols.md)

Review the proposed extent and add or remove a seed before accepting.

[![Adaptive and Compact settings beside the seed list and preview controls](assets/manual/seedpanel.png)](assets/manual/seedpanel.png)

### [Quantitative Statistics](manual/statinputs.md)

Check sample coverage and the source channel before interpreting the mean. [Compare slice area and volume](manual/runstats.md).

[![Ramp row showing 400 region positions and 400 covered voxels](assets/manual/rampresults.png)](assets/manual/rampresults.png)

## 3D and video

### [Surface rendering](manual/nested.md)

Lower the shell opacity to inspect the inner objects without hiding the outer surface.

[![Visibility and opacity controls beside a translucent shell containing several labeled structures](assets/manual/z-glass.png)](assets/manual/z-glass.png)

### [Volume rendering](manual/density.md)

Compare the central bar as the source opacity changes. [Inspect ray sampling](manual/density.md).

[![Three CT opacity settings for a synthetic volume](assets/manual/z-density.png)](assets/manual/z-density.png)

### [Quantitative heatmap](manual/spectrum.md)

Shells supplies the geometry. Gradient supplies the values. Keep the range and units with the exported image.

[![A surface colored by the synthetic Gradient image with a numerical legend](assets/manual/z-spectrum.png)](assets/manual/z-spectrum.png)

### [Rotation demonstration](manual/finalfilm.md)

These are actual frames from the eight-second, 30 fps export. Reproduce the turn with **Save rotation video**. [Check the result in a player](manual/playback.md).

[![Start, midpoint and final frames of the synthetic 720p rotation](assets/manual/z-film6.png)](assets/manual/z-film6.png)

## Specialized workspaces

### [Vascular Workspace](manual/vessels.md)

Follow the path from the source image to the perpendicular section before measuring.

[![A synthetic vessel narrowing and its path in four linked views](assets/manual/v-four.png)](assets/manual/v-four.png)

### [Curved planar reconstruction](manual/comparecpr.md)

The appearance changes with the mapping. Compare the station at 66.5 mm in all three views.

[![Straightened, stretched and projected displays of one tortuous path](assets/manual/v-trio.png)](assets/manual/v-trio.png)

### [Lung Perfusion Workspace](manual/lungstart.md)

Confirm both volumes and the mask domain before setting the cutoff.

[![A synthetic fused map with matched background and overlay views](assets/manual/l-overview.png)](assets/manual/l-overview.png)

### [Perfusion defect fraction](manual/lungquick.md)

The displayed fraction changes from 4.5% to 4.9%. Keep the segmentation identity with the result.

[![Separate quick results for an original and postprocessed synthetic mask](assets/manual/l-quick.png)](assets/manual/l-quick.png)

## Batch

### [Dataset review](manual/blockroles.md)

Verify that each case has the intended pair before comparing labels.

[![Three saved cases with their assigned segmentation roles](assets/manual/b-dataset.png)](assets/manual/b-dataset.png)

### [Batch Workspace](manual/batchcalc.md)

Review the source role and the job history before exporting.

[![A quantitative calculation across three saved cases](assets/manual/b-quant.png)](assets/manual/b-quant.png)

### [Overlap comparison](manual/blockoverlap.md)

Inspect individual pairs before summarizing a cohort.

[![Case-level Dice and Jaccard columns for synthetic labels](assets/manual/b-individual.png)](assets/manual/b-individual.png)

### [Surface comparison](manual/blockhd.md)

Read the tolerance in millimeters alongside the score. Check the missing and empty cases.

[![Boundary distances and Surface Dice with the effective tolerance](assets/manual/b-distances.png)](assets/manual/b-distances.png)

## AI

### [AI Engines](manual/aiengines.md)

This profile has no installed engine. Check capabilities before selecting a device.

[![A fresh engine list with a local nnU-Net entry and qualification controls](assets/manual/a-engines.png)](assets/manual/a-engines.png)

### [AI Experiment](manual/aicases.md)

Inspect the cases that will enter training and keep the held-out subjects separate.

[![Dataset tab listing synthetic cases, coverage and geometry](assets/manual/a-tab0.png)](assets/manual/a-tab0.png)

### [Model management](manual/ailibrary.md)

The empty catalogue is expected. No trained models are bundled.

[![The model library and configured workflows on a fresh profile](assets/manual/a-library.png)](assets/manual/a-library.png)

### [Multi-model workflow configuration](manual/aieditor.md)

This is an unsaved teaching example. Define a new graph in [workflow JSON](manual/aijson.md). The editor adjusts exposed parameters of an existing definition.

[![Child revision editor showing the structure and selection rule with unresolved component references](assets/manual/a-workflow.png)](assets/manual/a-workflow.png)

## Help

### [Searchable offline Help](manual/help.md)

Press **F1**, type **ruler** and press Enter to search across the guide and FAQ.

[![Results for ruler alongside the illustrated distance lesson](assets/manual/search.png)](assets/manual/search.png)

[Quick Start](QUICK_START.md) · [Documentation](README.md) · [Back to PiriView](../README.md)
