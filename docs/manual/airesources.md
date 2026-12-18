# 128.1   Estimate the footprint of a study

**Count voxels before comparing computers.** A scalar 512 × 512 × 400 array contains 104,857,600 values. At four bytes per float32 value that is 400 MiB. Two such channels need 800 MiB just for their values. Decoding, resampling, masks, probability maps, temporary copies and the desktop require additional memory.

| Resource | What competes for it |
|---|---|
| System RAM | Desktop volumes, training workers, CPU tensors, cached arrays and output assembly. CPU-only runs rely on this pool. |
| GPU memory | Model weights, intermediate activations, work buffers and possibly output accumulation. Training also needs gradients and optimizer state. |
| Disk space | Installer downloads, Python environment, originals, portable copies, converted arrays, caches, multiple folds and deployment packages. |

At fixed physical extent, halving spacing in three dimensions gives approximately eight times as many samples. For training, doubling all three patch dimensions likewise gives eight times the input voxels per patch. Doubling batch size doubles the number of patches processed together. Actual peak memory also depends on the network and precision.

There is no universal minimum derived from these examples. Check free space on the system, temporary and output drives. Plan room for a second copy before exporting. Use **AI Engines…** for device availability and the experiment plan for its proposed patch and batch.

[Read the installation record and recover](ailogs.md) · [Install and work without an NVIDIA GPU](aicpu.md)
