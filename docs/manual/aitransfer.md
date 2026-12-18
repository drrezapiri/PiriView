# 145.4   Move from a CUDA host to CPU

**Tutorial 26 · Reuse the same deployment.** Start with the authorized portable folder from Tutorial 25, access to both computers and a compatible CT for later use.

1. On the training computer note the package ID, version, digest, configuration, folds, label order, cleanup and expected input. Preserve the experiment there.
2. Transfer the entire folder through an approved channel. Preserve subdirectories. Include usage restrictions separately when required. For a pipeline also export its revision and transfer each dependent package.
3. On the second computer prepare [CPU execution](aicpu.md). Use **Import folder…** for the copied package. Compare the selected version, identity and labels before enabling it.
4. Choose **CPU** for the intended application and review preparation on that device. A GPU path or Python executable from the training machine is not a portable dependency declaration.

Expect the same packaged network and postprocessing choices with a different execution device. Do not promise bitwise identical output across runtimes. If the model is listed but unavailable, inspect the required engine and version, missing relative files, compatibility and CPU memory. A workflow JSON alone cannot reinstall a missing model.

[Save trained weights for inference](aiexport.md) · [Find the predictor for a new image](aipalette.md)
