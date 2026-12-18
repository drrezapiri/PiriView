# 149.2   Run against pinned checkpoints

![Figure 474. The mapping, device and destination policy apply to the entire selection. Output identities come from the deployment.](../assets/manual/a-batchinput.png)

The dialog states a 30-minute limit per model stage, 16 GiB worker limit and 1 GiB limits for stored and float32 input. These ceilings are separate from physical memory, the prepared grid and model requirements. There is no free-form destination or per-case checkpoint selector here.

1. Choose **Review setup**. Read the SHA-256 review identity, stages, runtime and experimental warnings. Check each selected checkpoint’s channel, geometry and CT/HU interpretation.
2. Confirm trust for the exact files and runtime, acknowledge the reviewed cases and address any scientific warning. Changing device, mapping or deployment requires fresh review.
3. Choose **Run selected cases**. Read Case, Input checkpoint, Status, Outputs and Reason. Processing proceeds case by case. Record the run folder and distinguish computation from acceptance.

![Figure 475. Separate acknowledgements, run controls and the case history header.](../assets/manual/a-batchtrust.png)

If setup fails because a role resolves twice, correct the saved assignments before starting a new setup. An apparently similar study in a different case cannot supply the missing input.

[Set up a saved collection](aibatch.md) · [Recover and review cases individually](aibatchretry.md)
