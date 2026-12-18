# 53.2   Know what travels with the case

A workspace switch stays within the current case. Before replacing a case, closing the application or moving computers, explicitly save the project. A session checkpoint is not a backup.

| Object | Switch workspace | Leave case and reopen saved project |
| --- | --- | --- |
| Named paths and smoothing | Retained | Saved geometry, controls, method and visibility return. |
| Saved sections | Retained | Position, colour, marker and display definition return. |
| Derived cells | Can be hidden or detached while away | Mode, angle by mode, FOV, slab, zoom, pan, window, display rotation and pathline settings are definitions. Pixels rebuild. |
| Diameter graph | Can recompute | Visibility belongs to the CPR cell. Select the correct label to regenerate samples. |
| Measurements | Committed records stay | Original plane or surface, result geometry and association persist. |
| Mask | Committed edits stay | Verify the saved segmentation and image mapping. |
| Tool, selected row, preview | Can reset | Recheck selection. No recovery of a temporary proposal, drag or Undo stack. |

If a referenced image is missing, locate the exact original using [project recovery](recover.md). Matching a filename alone is insufficient. Changed shape, origin, orientation, spacing or frame can make the path source incompatible. Avoid attaching saved geometry to a resampled substitute. Keep a separate backup with local identity information where applicable.

[Saving](saveartery.md) · [Exports](exportv.md) · [Identity](backup.md)
