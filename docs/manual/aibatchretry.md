# 149.3   Recover and review cases individually

Select the saved run in history. Read its channel and device again. **Resume / retry selected rows** uses that saved configuration even if the upper controls changed. Select failed or interrupted cases explicitly. An empty selection means all unfinished cases. Read the confirmation. Failed work restarts. Completed and accepted outputs are not recomputed.

1. Select exactly one **awaiting_review** row. Choose **Review one case…**. Inspect the legend, coverage and **Original axial preview slice** for each output. Confirm each only after inspection.
2. **Keep pending** defers a decision. **Reject pending case** marks the pending set rejected after confirmation and preserves the earlier checkpoints. Generating replacements requires new inference.
3. **Accept all reviewed outputs as new predictions** adds a saved checkpoint containing new segmentations and the existing annotations. Reopen the case to check the stored identities.

![Figure 476. Review and rejection act on pending cases. Statistics requires accepted outputs.](../assets/manual/a-batchoutput.png)

A changed software version, engine or model review may require a new run. If a source has changed since selection, inspect the current saved checkpoint. Avoid mixing results across versions. For the known in-panel Statistics shortcut issue use [the Batch manager route](blockpredstats.md).

[Run against pinned checkpoints](aibatchrun.md) · [Match subjects, visits and labels](aieval.md)
