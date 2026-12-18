# 75.2   Choose the right workspace

**Start interactively.** Check one image in Standard Viewer. Verify laterality, orientation and units, then inspect the mask on adjacent slices. An individual [Statistics](runstats.md) calculation lets you explore one label or an ROI, inspect the histogram and change the region. Save a reproducible mask before scaling up.

| Research question | Where to work |
|---|---|
| Is the centreline plausible? | Vascular Workspace. Review the path and orthogonal sections before analysing its measurements. |
| Which positions belong to a defect? | Lung Perfusion Workspace. Check the image pair, domain and cutoff. Take the resulting saved labels forward. |
| How do the same measures vary across saved cases? | Batch Workspace → Statistics… → Quantitative statistics. |
| Does each candidate reproduce a reference? | Batch Workspace → Statistics… → Segmentation comparison. |
| Which inputs should travel together? | Create Dataset… and review a Draft. Publish locally when it is complete. |
| Which model should I train? | Prepare compatible labelled inputs. Continue in AI Experiment with a suitable engine. |

An individual image dataset, a Batch project and a published Dataset have different lifetimes. Opening a published version does not repopulate the Batch case table. For this course keep the project available beside the practice files.

[Start the course](study7601.md) · [Prepare an experiment](study9901.md)
