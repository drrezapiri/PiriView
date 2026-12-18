# 146.1   Find the predictor for a new image

**Tutorial 19 · Prepare one prediction.** Use a trusted installed model or saved workflow, a compatible engine and an eligible original CT in Hounsfield units. The supplied shapes support design practice. Do not declare arbitrary Signal values to be CT.

1. Open the source in **File → Open**. Read its series information, orientation, dimensions and intensity units. Open **AI → AI Inference…**.
2. In **AI Segmentation** use **Manage…** if the required version is absent. Expand **Advanced / Model tools**. Search **Filter models**, restrict the version and choose the intended row.

![Figure 467. Inference palette with model tools expanded on a fresh profile. There are no installed weights.](../assets/manual/a-tools.png)

3. Compare Installation, Integrity, Runtime, Input compatibility and Evidence. Expand **Pipeline stage** entries to read **Declared ports**. Select the workflow revision where applicable. **Set as profile default** is a convenience for subsequent selection. Check the version on every run.

[Move from a CUDA host to CPU](aitransfer.md) · [Choose source, device and output scope](aiguided.md)
