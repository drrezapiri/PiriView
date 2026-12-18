# 128.4   Separate the driver, runtime and toolkit

The **driver** lets the operating system communicate with an NVIDIA card. The **CUDA runtime libraries** provide operations used by GPU-enabled software. The **toolkit** includes development tools for compiling CUDA software. An installed toolkit alone cannot turn a CPU build of PyTorch into a CUDA build.

| Managed setup in this edition | Selected by the installation worker |
|---|---|
| Python | A dedicated environment created with venv and copied interpreter files. The packaged desktop can extract its verified Python base into .base. |
| CPU | PyTorch 2.11.0 from the PyTorch CPU wheel index. |
| CUDA | PyTorch 2.11.0 from the cu128 index. A compatible build brings its runtime dependencies. The worker does not install a graphics driver. |
| Framework | nnunetv2 2.8.1 and dependencies from the Python Package Index. |

These are the bundled installation instructions for this edition. An existing environment must satisfy the actual imports and command interfaces. Package availability also depends on platform and Python version.

**Switching.** If the environment exposes both CPU and CUDA, change the job setting. A CPU-only build requires an environment change to use CUDA. Advanced does not retrofit an installed environment. Record the previous interpreter and packages, stop work and use the [replacement procedure](ailogs.md).

> An available GPU means basic framework arithmetic worked. It cannot predict whether a specific model fits. An unsupported driver, missing runtime dependency or inaccessible device can leave CPU available with a warning.

[Install CUDA and select one device](aicuda.md) · [Register a trusted environment](aiexternal.md)
