# PiriView documentation

[Install PiriView 0.1.0](INSTALLATION.md#choose-your-source) · [Quick Start](QUICK_START.md) · [Feature gallery](GALLERY.md) · [Full User Manual](USER_GUIDE.md) · [FAQ](../FAQ.md)

Choose a task below or search **Help → User Guide** with **F1**. The illustrated edition includes 727 offline topics and 381 FAQ answers. The [task index](reference/tasks.md), [glossary](reference/lexicon1.md) and [alphabetical index](reference/index1.md) use the same lessons as the manual.

| I want to… | Start here | Check my result |
| --- | --- | --- |
| Open an image | [Import and units](OPEN_IMPORT.md) | [Verify a scalar map](manual/mapreview.md) |
| Compare planes or sources | [MPR](manual/planes.md) · [Oblique](manual/oblique.md) | [PET and CT fusion](manual/petpair.md) |
| Build a segmentation | [Brush](manual/paint.md) · [Smart Seeded 3D](manual/smartcontrols.md) | [Postprocessing](manual/postcheck.md) · [Export](SELECTIVE_EXPORT.md) |
| Measure a region | [Statistics](manual/runstats.md) | [Sample coverage](manual/statinputs.md) · [Definitions](STATISTICS_SPEC.md) |
| Render a scene | [First 3D scene](manual/firstscene.md) · [Heatmap](manual/spectrum.md) | [Rotation video](manual/finalfilm.md) |
| Follow a vessel | [Vascular Workspace](manual/vessels.md) | [Compare CPR modes](manual/comparecpr.md) |
| Quantify perfusion | [Lung Perfusion Workspace](manual/lungstart.md) | [Defect fraction](manual/lungquick.md) |
| Evaluate many cases | [Batch Workspace](manual/blocknew.md) | [Overlap](manual/blockoverlap.md) · [Surface distances](manual/blockhd.md) |
| Train or evaluate a model | [AI research](AI_RESEARCH.md) | [Prediction comparison](manual/aieval.md) |
| Repeat an analysis | [Reproducibility](RESEARCH.md) · [Project storage](PROJECT_FORMAT.md) | [What returns after reopening](manual/records.md) |
| Resolve a problem | [Troubleshooting](reference/problems.md) · [Graphics](manual/graphics.md) | [Known limitations](RESEARCH.md#known-limitations) |

## Practice files

The [172 tutorials](reference/lessons.md) use synthetic data. When included with a release, download **PiriView_Tutorial_Dataset.zip** from that release's **Assets**. Check [file hashes](INSTALLATION.md#verify-a-download), extract the whole archive and open `00-Start.html`. Keep compressed NIfTI files and their companion JSON files together. See the [folder guide](reference/kit.md). GitHub's automatic source ZIP contains generators, not the complete practice archive.

**Try the introductory case directly from source.** With the [Windows source environment](INSTALLATION.md#source-installation) and pydicom 3.0.2, run these commands from the repository root. Choose new output names if either already exists.

```powershell
.\.venv\Scripts\python.exe tools\manual\dataset.py .\Practice.zip
Expand-Archive -LiteralPath .\Practice.zip -DestinationPath .\Practice
```

This smaller subset supplies Thorax and Regions for [Quick Start](QUICK_START.md). The advanced lessons require the complete kit.

## PDF and offline access

Read the [manual as linked chapters](USER_GUIDE.md) now. When provided, choose **PiriView_User_Manual.pdf** in the matching release for the 856-page A4 edition. The Windows package includes it under **Start → PiriView → PiriView User Manual**. Local Help works without the PDF or an account.

[Research privacy](PRIVACY.md) · [Private reporting](../SECURITY.md) · [Manual sources and generators](../tools/manual/README.md) · [Project home](../README.md)
