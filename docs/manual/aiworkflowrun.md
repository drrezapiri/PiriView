# 153.1   Execute the exact saved revision

**Tutorial 29 · Run a saved pipeline.** Requires an eligible saved workflow, all matching model files, a qualified common engine and an appropriate original CT. Without these, follow the [guided screen](aiguided.md) and stop before execution.

1. Open **AI Inference…** and choose **AI Segmentation…**. In **Model / workflow** select the saved name and revision. If needed, use **Advanced / Model tools** to read declared stages and packages.
2. Select **Original source** and **Compute device**. Expand **Advanced / Technical details**. Compare the number of learned stages, exact files, label assumptions, warning and intended anatomy.
3. Confirm suitability and trust for the whole run. Acknowledge any scientific warning only if the proposed use is justified. Choose **Run segmentation**. Follow the active status and model-stage information. A selector operation does not require a separate weight file.
4. On success inspect every declared mask and selected-plane location. Follow [joint acceptance](aipending.md). Save the project. On uncertainty discard the pending set.

The run uses one device choice and a fresh prediction per learned stage. There is no interactive approval gate between these operations. Stage evidence and selection information accompany the returned results.

[Adapt a definition to installed components](aistructure.md) · [Understand what can stop a workflow](aistoprule.md)
