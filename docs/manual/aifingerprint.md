# 135.1   Understand the planning step

A neural network learns by adjusting many numerical weights. It cannot infer that the third image channel changed meaning halfway through a collection. PiriView binds channels, classes and case membership before handing the converted images to nnU-Net v2. The framework then decides how to present those data to the network.

![Figure 441. Explanatory diagram. Planning a representation, fitting a network and assessing its predictions are separate operations.](../assets/manual/a-training.png)

**Fingerprint.** The planner needs more than the case count. It summarizes shapes after cropping, spacings and intensity information. Thick slices and fine in-plane spacing can require different treatment along the three axes. Keep the independent test cohort outside the planning Dataset.

**Plan.** The framework selects a target grid, patch geometry, network topology and a batch proposal for each applicable configuration. The patch is the piece of the image seen in one training sample. With 1 mm isotropic spacing, a 64-voxel edge spans 64 mm. At 2 mm the same number of samples spans 128 mm with less local detail.

[Repair a partition without leaking cases](aifolderror.md) · [Prepare the first experiment](aiprepstep.md)
