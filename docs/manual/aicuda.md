# 128.3   Install CUDA and select one device

**Tutorial 4 · Request GPU work.** You need a compatible NVIDIA device and driver. Obtain local support for driver installation on managed workstations.

1. In **AI Engines… → Advanced** choose **CUDA 12.8 (NVIDIA)**. Use the managed installation steps or register a trusted GPU environment.
2. Inspect **Usable devices**. **Diagnose / Test** can establish session evidence on the configured interpreter. Details can show a device ID, name and total memory in bytes. Total memory is different from memory available to this job.
3. In **Training Setup → Advanced → Compute device** select **CUDA** and choose the intended indexed device. Check the saved choice. For prediction, review the device in the prediction window independently.

![Figure 425. The package selector controls installation. A job still needs a qualified device.](../assets/manual/a-cuda.png)

**Automatic (recommended)** prefers a qualified accelerator, otherwise an available CPU. The provider can examine up to 16 CUDA indices, starting at zero. A requested unavailable index needs correction. There is no general multi-GPU scheduling, precision, VRAM budget or Apple Metal selector.

If a task runs on CPU unexpectedly, check the installed variant, device list and job preference separately. On memory failure, free competing allocations, consider a smaller supported batch or a compatible CPU route. Preserve the failed run and settings before starting a different plan.

[Install and work without an NVIDIA GPU](aicpu.md) · [Separate the driver, runtime and toolkit](aipackages.md)
