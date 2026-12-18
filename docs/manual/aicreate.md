# 152.1   Begin with a one-component workflow

**Tutorial 27 · Build a reusable definition.** Begin with **AI/Design** for a reading exercise. For creation in the manager you need an installed compatible package. Registration of templates without their required packages will fail.

1. Open **AI Models…**. Select the intended single-component version. Inspect task, dimensions and named ports. Choose **Create single-stage workflow…**. Supply a new ID such as **core_baseline** using lowercase letters, digits, dots, underscores or hyphens.
2. Locate the resulting entry under **Configured workflows**. Read Workflow, Revision, Parent and Pinned packages. The first revision uses the package display name, one model node and explicit connections to its declared inputs and outputs.
3. Choose **Export workflow JSON…** with an unused filename. Retain the original for reference. It contains the definition and package references, without weights.

![Figure 481. Workflow controls before importing or creating an entry. Revision-specific actions need a selected row.](../assets/manual/a-wiring.png)

For several components the button refuses to guess stage order. Continue with the reviewed JSON route. The current manager has no graphical Add node or drag-to-connect canvas.

[Read the execution contract](aicontract.md) · [Read the two-model teaching definition](aijson.md)
