# 146.2   Choose source, device and output scope

![Figure 468. Guided AI Segmentation before a source or model has been supplied. Missing prerequisites keep execution unavailable.](../assets/manual/a-prediction.png)

1. Click **AI Segmentation…**. Select **Model / workflow**, then **Original source**. Only one eligible original scalar channel is assigned here. Check for similarly named series from different visits. A blended display, screenshot or reference mask is not the source.
2. Choose **Compute device**. CPU is the initial explicit option. NVIDIA CUDA device 0–15 are addresses to request. An address does not establish availability.
3. For an eligible plane request check **Native axial slice (1-based; 2D only)** or the required **Slice metadata Text field** when offered. Confirm the associated case, axis and extent. A slice-wise 2D configuration can also describe prediction across a volume. Follow the declared input and output coverage.
4. Read the readiness text and any scientific warning. Check the pinned version and expected output labels. Configuration, folds and checkpoints travel with the selected model. Choose another reviewed version to change them.

[Find the predictor for a new image](aipalette.md) · [Review the request and start](aiconsent.md)
