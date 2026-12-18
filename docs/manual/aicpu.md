# 128.2   Install and work without an NVIDIA GPU

**Tutorial 3 · Prepare CPU execution.** Begin with no managed installation and a writable destination. No model is needed for steps 1–3.

1. Open **AI → AI Engines… → Advanced**. Choose **CPU (works without NVIDIA)**. Keep the default location unless the system drive is too small.
2. Select **Install**. After installation, look for CPU under usable devices. If unqualified, inspect Details and the [installation record](ailogs.md).
3. In **AI Experiment… → Training Setup → Advanced**, choose **Compute device → CPU** when available. Save settings. Only qualified choices can be offered.
4. For a trusted compatible model, select CPU again in the prediction controls. Review input compatibility and the CPU-specific preparation before starting.

![Figure 424. CPU package selection before installation. This screen does not establish that the engine is already installed.](../assets/manual/a-cpu.png)

Full training and eligible inference can run on CPU. Larger patches, many folds and repeated predictions may take substantial time and consume system RAM. Keep the original plan when comparing devices. Choosing CPU cannot fix a missing input channel or an incompatible trainer.

[Estimate the footprint of a study](airesources.md) · [Install CUDA and select one device](aicuda.md)
