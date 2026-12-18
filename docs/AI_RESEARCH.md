# AI research in PiriView

**No trained weights ship with PiriView.** You can inspect data and plan an experiment without an engine. Prediction requires compatible trained weights. Use a model you trained or one you have permission to obtain from a trusted source.

## Choose a starting point

| Goal | Start in | First check |
| --- | --- | --- |
| Inspect a learning task | [AI Experiment](manual/aiopen.md) | Verify image roles, geometry, target labels and subject membership. |
| Configure computation | [AI Engines](manual/aiengines.md) | Check the selected interpreter and the exact device. |
| Bring an existing model | [AI Models](manual/ailibrary.md) | Check the manifest, files, digest, training population and intended input. |
| Use a saved predictor | [AI Segmentation](manual/aiguided.md) | Supply an eligible original image and review the predicted mask before saving. |

## From cases to a trained model

1. **Prepare the data.** In Batch Workspace save the reviewed annotation for each case. Use **Create Dataset…**, confirm target roles, inspect the draft and publish the chosen revision locally. Keep a separate test cohort and group repeated examinations of each subject together. [Dataset exercise](manual/aipublish.md) · [Leakage checks](manual/aileak.md)
2. **Qualify an engine.** Choose **AI → AI Engines**. Use **Install** in a dedicated directory or **Add existing installation**. Run **Diagnose / Test**. Managed setup downloads packages including PyTorch and nnU-Net. CPU works without an NVIDIA GPU. CUDA requires compatible hardware, drivers and packages. Verify the selected device before a run. Keep engine environments independent of the desktop Python. [CPU setup](INSTALLATION.md#register-an-existing-cpu-engine-on-windows) · [CUDA](manual/aicuda.md)
3. **Configure a fit.** Open the published Dataset in **AI Experiment**, verify it and choose **Experiments → New experiment**. Document the split, eligible folds, preparation, configuration, augmentation and stopping point. Review failures and held-out results before selecting folds. [Experiment stages](manual/aiopen.md) · [Run controls](manual/airun.md)
4. **Preserve the model.** In **Models**, inspect details, choose **Save Model…** for a portable folder and **Add to AI Models** for local registration. Preserve the complete package, metadata and checksums. [Export guide](manual/aiexport.md)

## From a model to an evaluated result

Use **AI Models → Import folder…** on the complete [PiriView package](manual/aiimport.md) or an eligible [external nnU-Net results folder](EXTERNAL_NNUNET_IMPORT.md). Verify the origin before loading. Models and runtimes can execute code and carry separate terms. Check redistribution rights for weights, frameworks and training data separately.

Select **AI Inference… → AI Segmentation…**. Identify the original source, device, model revision and expected output labels. Inspect pending results in multiple planes. Accept or discard them explicitly and save the project. In [Batch evaluation](manual/blockpredstats.md), compare accepted outputs with independent references, reporting missing cases, mapping, overlap and boundary tolerance.

## Multi-model workflows and limits

A workflow can use one model to localize a structure, select a plane and pass that plane to another model. To author a new graph, prepare a [workflow JSON file](manual/aijson.md) and [bind its components](manual/aistructure.md). **Duplicate / configure…** edits exposed settings on a child revision. Retain the graph, model digests, selector rule and outputs. The teaching definitions have no runnable weights.

- Guided prediction assigns one eligible original scalar channel. The external nnU-Net adapter has additional CT, plan and trainer restrictions. A multichannel training setup does not establish prediction compatibility.
- **Resume** continues a compatible fit. **Restart** begins a new fit. General-purpose fine-tuning of an imported predictor is unavailable.
- Check every stage of a [saved workflow](manual/aiworkflowrun.md). An upstream error can change downstream inputs. Validate outputs independently for the research question.

[Reproducibility](RESEARCH.md) · [Privacy](PRIVACY.md) · [User Manual](USER_GUIDE.md)
