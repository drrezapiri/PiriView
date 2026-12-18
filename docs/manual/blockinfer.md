# 124.1   Review an eligible model and CT channel

This optional workflow requires an independently configured AI engine and suitable trusted model or workflow. The three Signal volumes are arbitrary intensities. Do not declare them CT/HU. No trained model is supplied with this exercise.

![Figure 414. The setup needs an explicit saved model or workflow, source role and execution device.](../assets/manual/b-inference.png)

1. Select 1–128 distinct saved cases with read and edit access. Click **AI inference…**. Verify a single original CT/HU channel role resolves exactly once in every case.
2. Choose a saved 3D model or compatible workflow. Standalone 2D and manually captured slice overrides cannot be broadcast. For automated slice selection use a compatible saved workflow.
3. Choose CPU or the intended CUDA index (0–15). A listed device still needs runtime support and available resources.

The dialog lists a 30-minute model-stage limit, 16 GiB worker limit and 1 GiB stored and float32 input constraints. The plan and available memory also matter. Check the declared modality independently of values and filenames.

[Resolve a changed field or repeated return](blockconflict.md) · [Inspect the setup and resume eligible cases](blocktrust.md)
