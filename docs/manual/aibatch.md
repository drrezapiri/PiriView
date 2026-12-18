# 149.1   Set up a saved collection

**Tutorial 22 · Apply one setup to several saved cases.** Use a Batch project with authorized original CT/HU cases, a compatible registered 3D model or saved workflow and a configured engine. For setup practice inspect the synthetic case list without confirming compatibility.

![Figure 473. A dozen synthetic saved cases selected before model assignment. No prediction has been requested.](../assets/manual/a-batch.png)

1. In **File → Batch Workspace…** select 1–128 distinct saved cases with read and edit access. Save recent case changes first. Choose **AI inference…**.
2. Choose **Model / workflow**. Set **CT input ← case channel** to the role that resolves to exactly one original CT in every case. Check acquisitions and units independently. The current viewer image does not override saved checkpoints.
3. Choose **Execution device**. Standalone 2D prediction and manual plane overrides cannot be broadcast. For automatic plane selection use an eligible [workflow](aipipeline.md).

[Correct a copy and retain the original](aiedit.md) · [Run against pinned checkpoints](aibatchrun.md)
