# 151.1   Distinguish a workflow from an ensemble

In the interface, a saved prediction pipeline is a **workflow**. It describes the image entering the process, the components receiving it, the data passed between them and the outputs returned for inspection.

![Figure 480. Explanatory design. The second model sees an original image plane selected with help from the first segmentation.](../assets/manual/a-pipeline.png)

| Term | What changes? |
|---|---|
| Single model | One component maps its required image to a labelmap. |
| Fold ensemble | Within a component, compatible fits contribute logits to the same prediction. |
| Multi-stage workflow | Distinct operations exchange typed image, label or plane information. |
| nnU-Net cascade | A particular framework architecture with a previous-stage dependency. This is outside the current adapter. |
| Batch inference | The same selected predictor or workflow repeats over several saved cases. No case supplies input to the next. |

The **AI Experiment** training configuration is for a fit. A prediction workflow neither trains the components together nor automatically imports their engines.

[Export a comparison for another researcher](aiexcel.md) · [Read the execution contract](aicontract.md)
