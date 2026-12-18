# 106.2   Decide whether a repair is justified

Select a flagged case and identify the specific mask and reference. Look for wrong source choice before considering grid correction. Separate a disagreement between drawings from a disagreement between physical frames.

| Audit result | What to do |
|---|---|
| Exact | Check anatomy and label identity. A matching grid alone establishes neither. |
| Valid different grid | Inspect physical overlap, spacing and the reviewed mapping. Preserve native sampling information. |
| Auto-repaired or Manually repaired | Review the recorded correction, visual alignment and coverage before reusing the case. |
| Automatic repair available | Inspect the proposal. This status precedes the creation of a corrected checkpoint. |
| Needs review or Incompatible | Recheck orientation and source identity. Recover a correct source or resolve the association explicitly. |
| Missing reference or Unsupported | Restore the intended input or use a supported import path. Exclude unresolved cases from the affected analysis. |

Choose **Apply safe automatic repairs…** only for the listed high-confidence associations. Review the count and confirm. The operation retains earlier checkpoints, writes corrected revisions and repeats the audit. Read individual failures. Ambiguous cases remain for review.

Use **Export QC report…** for the current audit JSON. Retain the audited checkpoint identities with the study record. Repeat the audit after changing the input. Verify the resulting revision and review status before rerunning Statistics.

[Audit saved image and mask relationships](blockqc.md) · [Choose exactly what to carry forward](blockselect.md)
