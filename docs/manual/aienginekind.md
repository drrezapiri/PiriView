# 127.3   Match the framework to the task

The application registers one execution provider. This comparison separates what that engine offers from what the surrounding tools store.

| Item | Supported use in this build |
|---|---|
| Local nnU-Net | Local image segmentation. Training, checkpoint recovery and inference use nnU-Net v2 in a separate Python environment. CPU and qualified NVIDIA CUDA devices are exposed. |
| AI Experiment | Reads a portable PiriView Dataset. It translates eligible images and reference labels into nnU-Net inputs and tracks training work. |
| AI Models | Accepts PiriView model folders and supported trained nnU-Net directories. Compatibility depends on the component contract, files and runtime. |
| AI Inference | Produces proposed segmentation maps for compatible sources. Batch has a narrower saved CT/HU route. |
| Workflow registry | Pins model components and their connections. It supplies no additional training backend. |

**Before obtaining a package**, ask for the expected modality, channel order, intensity units, spatial dimensions, output labels, trainer, plan, configuration and fold files. A standalone PyTorch weight file, an ONNX file or an arbitrary Python script is insufficient. Other training frameworks and general-purpose classification are outside this provider.

**Support is operation-specific.** A model design available for training may still lack an executable input route in this viewer. Check deployment constraints before committing a cohort.

[Interpret readiness and disabled actions](aistatus.md) · [Install the managed environment](aiinstall.md)
