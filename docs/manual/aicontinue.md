# 139.3   Move an experiment without losing meaning

**Resume** continues compatible saved state. **Restart** begins a new fit. **Fine-tuning** would initialize a different training task from learned weights. The local experiment controls do not turn an imported predictor into such a training initializer.

| Keep together | Reason |
|---|---|
| Immutable Dataset, manifest and exact task | Recover the intended inputs and label order. An updated segmentation changes identity. |
| Experiment companion, configuration and partition history | Recover membership, attempts, saved recipes and the candidate model draft. |
| Workspace, custom output locations, plans, preprocessing and fold trees | Retain checkpoints, optimizer state where written, ownership records, native validation files and logs. |
| Whole .pirimodel folder | Portable prediction package, separate from the editable experiment and recovery tree. |

A display rename is not a storage migration. Reopen through the Dataset and confirm the same experiment identity. A copied Dataset alone can appear to have no prior work. External directories may still point to the original location after a move. Restore the original layout if references fail. Do not edit ownership hashes to force a resume.

Preserve a separate model package and a backup of the study before deletion. An independently installed model can survive removal of its source experiment. It does not restore that experiment’s lost assignments or history.

[Recover a stopped attempt](airesume.md) · [Read a learning curve without overclaiming](ailearning.md)
