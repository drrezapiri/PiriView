![PiriView • Medical Imaging Research Platform](docs/assets/github/piriview-banner.png)

PiriView is an open-source medical imaging platform for image visualization, segmentation, quantitative analysis, specialized imaging workflows and artificial intelligence research.

[`PiriView 0.1.0`](CITATION.cff)  [`GPL-3.0-only`](LICENSE)  [`Python ≥ 3.11`](pyproject.toml)  [`Windows x64`](docs/INSTALLATION.md)  [`Offline Help`](docs/manual/help.md)

**[Install](docs/INSTALLATION.md)** · **[Quick Start](docs/QUICK_START.md)** · [Features](#features) · [Screenshots](docs/GALLERY.md) · [User Manual](docs/USER_GUIDE.md) · [Tutorial dataset](docs/README.md#practice-files) · [FAQ](FAQ.md)

[Research](docs/RESEARCH.md) · [Citation](#citation) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [License](LICENSE)

[![Lung Perfusion Workspace showing a fused synthetic thorax beside its anatomical image and scalar map](docs/assets/manual/l-overview.png)](docs/manual/lungstart.md)

*Lung Perfusion Workspace. Check the fused view against both source images before defining the lung mask. [Follow this synthetic example](docs/manual/lungstart.md).*

> PiriView is developed for medical imaging research and educational purposes. It has not been validated for clinical diagnostic use. Users are responsible for independently verifying results and determining suitability for their intended application.

## Features

Radiologists, nuclear medicine researchers, engineers and students can follow a measurement from a single image to a cohort comparison. Start with a local workspace. No account is required. [Optional collaboration](docs/ACCOUNTS.md) requires a configured service.

| Task | What you can do |
| --- | --- |
| [View and align images](docs/OPEN_IMPORT.md) | Open DICOM, supported compressed series, reconstructed iodine maps and NIfTI. Synchronize views, adjust window and level, inspect orthogonal or oblique planes and check fusion alignment. |
| [Segment a structure](docs/manual/paint.md) | Draw labels, threshold a range or grow from seeds. Preview Smart Seeded 3D, inspect connected components, postprocess masks and [exchange labelmaps](docs/SELECTIVE_EXPORT.md). |
| [Measure and quantify](docs/manual/runstats.md) | Measure distances, draw an ROI or use Smart ROI. Check units, coverage and intensity statistics on a captured slice or across a volume. |
| [Render in 3D](docs/manual/firstscene.md) | Inspect surfaces and volumes, change transparency, crop or clip a scene, color a surface by intensity and export PNG or MP4. |
| [Vascular Workspace](docs/manual/vessels.md) | Create paths manually or from CT or a segmentation. Compare straightened, stretched and projected CPR with orthogonal sections and vessel measurements. |
| [Lung Perfusion Workspace](docs/manual/lungintro.md) | Fuse anatomy with a scalar map, apply a mask, classify by threshold, compare postprocessing packages and inspect the defect fraction and 3D result. |
| [Batch Workspace](docs/manual/blocknew.md) | Review multiple cases, preserve snapshots, calculate statistics, compare segmentations using overlap and surface metrics, and export Excel or CSV tables. |
| [AI research](docs/AI_RESEARCH.md) | Configure independent engines, train and evaluate nnU-Net models, import or export packages and run versioned prediction workflows. |

[![Three views of the same synthetic vessel path in straightened, stretched and projected CPR](docs/assets/manual/v-trio.png)](docs/manual/comparecpr.md)

*One path, three reconstructions. Compare the same 66.5 mm station in each view. [Explore the gallery](docs/GALLERY.md).*

## Installation

**PiriView 0.1.0 installs from source.** On [GitHub](https://github.com/drrezapiri/PiriView), choose **Code → Download ZIP** for the current branch. For a reproducible study, use the [versioned source archive](docs/INSTALLATION.md#choose-your-source) when available. A standalone Windows x64 installer is planned pending redistribution clearance.

**Windows PowerShell.** Extract the source archive. Open the folder containing `pyproject.toml`. This example uses Python 3.12 and includes the optional 3D dependencies.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install ".[three_d]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m piriview.main
```

For a base install, replace `".[three_d]"` with `.`. Package downloads need internet access unless cached. See [other environments and offline setup](docs/INSTALLATION.md#source-installation).

## Getting started

1. Open a local workspace. Press **Ctrl+O** and pair the synthetic Thorax image with the Regions labelmap.
2. On axial slice **33/65**, measure between the two bright centers. Expect approximately **60 mm**.
3. Draw a new label, measure its volume in **Statistics**, then save and reopen the project with its original images available.

[Walk through the exercise](docs/QUICK_START.md) · [Get the practice files](docs/README.md#practice-files) · [Check the reference values](docs/reference/case.md)

## Documentation and tutorials

Browse the [complete manual online](docs/USER_GUIDE.md) or press **F1** to search the installed guide and FAQ offline. The illustrated edition has 160 chapters and 490 figures. The [documentation index](docs/README.md) explains the separate PDF and synthetic dataset and links directly to the exercises.

[![Three frames from an eight-second rotation of synthetic labels inside a translucent shell](docs/assets/manual/z-film6.png)](docs/manual/finalfilm.md)

*Frames 0, 120 and 239 of a PiriView rotation export. [Recreate the turn](docs/manual/finalfilm.md) or [inspect the heatmap controls](docs/manual/spectrum.md).*

## Artificial intelligence

Use **AI Engines** to qualify a separate CPU or compatible GPU environment. In **AI Experiment**, review the dataset, split subjects, run training and inspect held-out results. No trained weights are supplied. Train a model or import one from a trusted source. Check the applicable licenses and input assumptions before use.

The current prediction adapter has single-channel limits. New multi-stage workflows require a JSON definition. The editor can adjust declared parameters in a child revision. General-purpose fine-tuning is unavailable. [Read the AI workflow guide](docs/AI_RESEARCH.md).

## Research use

Record the build, inputs, source units, segmentation parameters, metric definitions and exclusions. Compare masks in physical space. A saved project can depend on external files. Keep those files with your study records. See [reproducibility and known limitations](docs/RESEARCH.md) and [privacy guidance](docs/PRIVACY.md).

## Citation

Citation is voluntary. Record the version shown in **Help → About PiriView** and the source revision where available. See [CITATION.cff](CITATION.cff) and the [BibTeX example](docs/RESEARCH.md#citation).

## Contributing

Start with a synthetic reproduction, a documentation correction or a focused change. Read [Contributing](CONTRIBUTING.md) before sharing examples.

## Security

Keep vulnerabilities out of public issues and pull requests. Follow the [confidential reporting policy](SECURITY.md). Never submit patient data, credentials or private projects.

## License

Owner-controlled material is licensed under [GNU GPL version 3 only](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) and [copyright information](COPYRIGHT.md) for separate terms.

Developed by **Reza Piri** · Copyright © 2026 Reza Piri
