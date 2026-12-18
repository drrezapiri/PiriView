# 130.1   What nnU-Net plans and what you decide

The “self-configuring” part of nnU-Net starts with measurements of a dataset. The fingerprint describes features such as image shapes, spacing and intensity statistics. The planner uses them to choose candidate representations, target spacing, patch geometry and a network plan. A fingerprint in this sense differs from the SHA-256 digest that identifies particular files.

![Figure 429. Explanatory diagram. The researcher controls the first three decisions. The framework implements conversion-dependent planning and preprocessing.](../assets/manual/a-prepare.png)

A **patch** is a small region presented to the network. A two-dimensional plan learns from in-plane patches. A volumetric plan can also use information across slices. Multiple independent fits on different partitions can later contribute to an ensemble.

The engine cannot decide which studies belong to the same person, what a label means, whether a boundary is correct or whether a model should be used elsewhere. Make these choices before looking at test results.

[Resolve installation and device problems](aienvfix.md) · [Build a twelve-case teaching project](aipractice.md)
