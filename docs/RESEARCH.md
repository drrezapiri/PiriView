# Reproducible imaging research

PiriView is developed for medical imaging research and educational purposes. It has not been validated for clinical diagnostic use. Users are responsible for independently verifying results and determining suitability for their intended application.

## What to preserve for each analysis

| Record | Include |
| --- | --- |
| Software | Version from **Help → About PiriView**, commit or installer SHA-256, OS, relevant libraries, device and driver. Preserve any modifications. |
| Inputs | Study-specific coded IDs, acquisition and reconstruction, series roles, input hashes, geometry, units, rescale values, alignment and interpolation. Keep the re-identification key separately. |
| Region definition | Reader, reference image, label mapping, anatomy, plane or volume, method, thresholds and endpoint inclusion, seed locations, cleanup operations in order, and any manual corrections. |
| Calculation | [Metric definition](STATISTICS_SPEC.md), source channel, mask, valid samples, spacing, units, missing values, exclusions, slice or volume scope and aggregation. Preserve the exported table with its settings. |
| Cohort | Inclusion rules, case list, saved checkpoints, [snapshot and source files](manual/blocksnapshot.md), Dataset revision, label pairings and [surface tolerance](manual/blocktolerance.md). Keep case-level results alongside pooled estimates. |
| Learning | Dataset split by subject, engine versions, model ID, package digest, configuration, folds, seeds, training checkpoint, inference device, workflow revision and review decisions. Preserve the independent evaluation protocol. |

Save the project explicitly. Keep original images, detached data files and every referenced DICOM instance available. Reopen a copy and compare the [restored state](manual/records.md) with the recorded settings. Back up experiments and model directories separately. A project alone cannot reproduce a changing input, external model or driver environment.

## Check a result before scaling up

- **Calibration.** On the [synthetic Thorax case](reference/case.md), the bright centers are 60 mm apart. A mismatch warrants checking planes and spacing first.
- **Scope.** In the [Ramp exercise](manual/runstats.md), the same label covers 800 mm³ over the volume and 80 mm² on the specified slice. Report the scope with the units.
- **Perfusion.** Record the selected mask, effective cutoff, valid domain and processing recipe. Recalculate the [defect fraction](manual/lungquick.md) from the defect and normal volumes. Compare sensitivity to a changed threshold. Synthetic intensities do not establish clinical cutoffs.
- **Agreement.** Use paired labels and a common physical grid. Report [Dice and Jaccard](manual/blockoverlap.md) with distance metrics and [Surface Dice](manual/blockhd.md). Record the tolerance, empty-mask handling and eligible case count. Treat missing predictions explicitly.

## Known limitations

| Observation | Practical check |
| --- | --- |
| The Left and Right 3D presets can disagree with the orientation marker. | Confirm laterality on the [original 2D views](manual/lungscene.md) and physical coordinates. |
| A CT-generated path can show a manual-path tooltip. | [Name the path](manual/traceguide.md) with its method and record how you generated it. |
| A reopened lung case can show a different live cutoff. | Inspect the [recorded classification](manual/records.md) and re-enter the intended cutoff before regenerating. |
| Lung Perfusion's AI Inference tab is a placeholder. | Use the main AI tools on eligible images or supply a [verified mask](manual/lungmethods.md). |
| The Statistics shortcut in Batch inference can fail. | Use **Statistics… → Statistics on accepted predictions…** from the [Batch manager](manual/blockpredstats.md). |
| Guided prediction, workflow editing and training have limits. | Review [input channels, JSON definitions and fine-tuning](AI_RESEARCH.md#multi-model-workflows-and-limits) before designing a study. |

## Citation

Citation is voluntary. Use [CITATION.cff](../CITATION.cff) for this source version or **Help → Cite PiriView** in the application. In publications, identify the software version actually used. Add the source revision or installer digest in your methods. Cite third-party algorithms, models and datasets separately.

```bibtex
@misc{piri_piriview,
  author = {Piri, Reza},
  title = {{PiriView}},
  howpublished = {Computer software},
  note = {Version 0.1.0},
  url = {https://github.com/drrezapiri/PiriView}
}
```

[Privacy](PRIVACY.md) · [Documentation](README.md)
