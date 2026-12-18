# 156.3   Recover a rejected training design

| First observed problem | What to inspect |
|---|---|
| A required channel is missing | Compare the saved role and acquisition in each case. Correct the association and republish. An unrelated image with matching dimensions is no substitute. |
| Image and mask grids differ | Compare affine, units, orientation, dimensions and physical overlap. Reopen the original [association](readmask.md). A plausible screen overlay alone does not supply aligned training arrays. |
| Invalid class values or overlap | Review integer codes and sidecars. Keep background 0 and a consistent foreground mapping. Adjudicate genuinely overlapping targets before creating an exclusive map. |
| A case is excluded | Inspect Details for missing data, duplicate content, incomplete annotation or incompatible geometry. Resolve the cause rather than changing identity strings. |
| Selected slice fails | Verify the correct Text field, source hash, axis, count and index. Capture again on the correct original before publishing. |
| Planning fails | Inspect generated metadata, chosen number, dimensions, free space and first launcher message. Keep output outside the immutable Dataset. Discover configurations again on a saved compatible study. |
| Preprocessing remains required | Review the revision, engine and normalization. A new plan or edited source class can invalidate previous representations. |

If a published reference is wrong, correct the source case and create a new Dataset revision. Preserve old results under their actual inputs.

[Resolve device and storage failures](aihelpmemory.md) · [Resolve a blocked or interrupted fit](aihelpfit.md)
