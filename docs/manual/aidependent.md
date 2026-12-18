# 154.2   Build a localization and measurement study

**Research design.** The first network locates a named structure in 3D. A deterministic selector chooses a plane. The second network labels structures on that plane. Read the [diagram](aiedges.md) with l3.workflow.json.

1. Specify the level, the selection rule, the policy for absent targets and the reference reading protocol before collecting any predictions.
2. Retain the 3D locator result as a declared output. Keep selected_plane for the index and affine. A correct-looking second mask cannot establish that the correct level was selected.
3. For each case record whether localization succeeded, whether the selected plane matched the intended anatomy and whether tissue segmentation was assessable. Record unavailable cases in the denominator of the relevant step.
4. Compare the tissue mask to a reference on the same physical plane. At 0.8 × 0.8 mm spacing, 250 positive pixels occupy 160 mm². This educational area is not an observed model result or a whole-organ volume.
5. Preserve raw proposals before manual correction. Report plane-selection errors separately from boundary errors on correct planes.

A lung mask directly multiplied into another model’s input, a vessel crop routed to a branch model or an if/else decision based on measured volume would require other operations. They are outside this editor’s current execution contract.

[Send one CT to independent models](aiparallel.md) · [Return to the same experiment](aireopen.md)
