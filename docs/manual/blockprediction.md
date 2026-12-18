# 124.3   Inspect every output before acceptance

Select exactly one **awaiting_review** row. Choose **Review one case…**. The application validates the saved candidates and source before presenting the output selector.

![Figure 417. Review or reject a pending case before measuring accepted outputs.](../assets/manual/b-output.png)

1. Select an output. Read its coverage and legend. Move **Original axial preview slice** through the relevant extent. Check orientation and association with the intended source, including empty and edge slices.
2. Confirm inspection for that output only. Repeat for every output in the case. Use **Keep pending** if any question remains.
3. **Accept all reviewed outputs as new predictions** adds new prediction segmentations in another saved checkpoint. Existing annotations remain. Reopen the case to check label identity, coverage and provenance.

**Reject pending case** marks the pending outputs rejected after confirmation and preserves existing checkpoints. A new inference run is needed to generate replacements. A completed computation and a reviewed prediction are different states. Acceptance does not establish a reference annotation.

[Inspect the setup and resume eligible cases](blocktrust.md) · [Measure accepted predictions from the manager](blockpredstats.md)
