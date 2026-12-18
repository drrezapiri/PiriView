# 136.4   Set compute, epochs and batch size

![Figure 445. Enlarged advanced options. The upper summary reflects the selected model and saved or planned values.](../assets/manual/a-epochs.png)

**Epochs.** Zero displays **Model default**. The stock nnUNetTrainer schedule uses 1,000 epochs. An explicit override is 1–100,000. More epochs mean more optimization cycles and log output. Fewer stop earlier and can leave the model underfit. This changes duration more directly than peak patch memory. An epoch can consist of a defined number of patch updates rather than one visit to every voxel.

**Compute device.** **Automatic (recommended)** prefers a qualified accelerator when available and otherwise uses CPU. Select **CPU** to pin host execution or **CUDA**, then **CUDA device** by reported ID and name. The list depends on engine capability. Confirm the resolved device before starting.

**Batch size.** Zero means **Automatic (nnU-Net plan)**. An override accepts 1–128 samples per update. Doubling a batch from 2 to 4 doubles the input elements at fixed patch and channel count. Network memory does not scale exactly this way. Larger batches change gradient averaging and may exhaust memory. Smaller batches reduce activation storage but can alter optimization. Recheck after switching configuration, which can reset the override.

[Select specific training planes](aislices.md) · [Save the identity of the fit](aiplans.md)
