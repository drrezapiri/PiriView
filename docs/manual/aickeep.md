# 139.1   Distinguish three checkpoint files

**Tutorial 15 · Decide what to retain.** Use **Run** and the persistent attempt folder of an existing authorized fit. Without a fit, read the pending example in [the queue](aiqueue.md). Its **Resume** entries say No.

1. Match the row to its configuration, fold and attempt. Inspect **Details** and record the log location.
2. Identify files by role using the table. Preserve metadata and sidecars beside the files. Do not rename a best checkpoint to final.
3. Inspect **Results** for the selected fold and **Models** for eligibility. A missing final file is grounds to recover the fit before full deployment.

| File | Meaning |
|---|---|
| checkpoint_latest.pth | Periodic state. May lag the final logged epoch or disappear on completion. Work since that save can be lost. |
| checkpoint_best.pth | State selected by the trainer’s criterion during development. May come from an earlier epoch. It makes no claim about external performance. |
| checkpoint_final.pth | End-of-fit state. Required by the local experiment deployment provider for every included completed fold. |

Saved tensors are the learned parameters. A training checkpoint may additionally contain epoch, optimizer buffers, scaling state, history and trainer configuration. Inference uses the network and compatible metadata. Isolated tensors cannot reconstruct the training job.

[Read a live or historical log](ailogread.md) · [Recover a stopped attempt](airesume.md)
