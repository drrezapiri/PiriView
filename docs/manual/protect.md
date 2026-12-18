# 15.4   Protect the reference before editing

> **Stop before editing**   Save a clean project with **File → Save Project As…**. Use a new filename for each experiment. Keep the referenced files. Undo history is temporary.

## If an action is disabled

1. Select the intended cell. Use a loaded image, a supported plane and **Slab Off**. Finish or cancel any gesture, calculation or preview.
2. Expand the segmentation and select a visible, unlocked label. Inspect **Associated series…** and its label subset. The label must belong to this image. Correct the membership only after checking spatial agreement.
3. Read the status beneath the tools. A reference-only map or restricted case may prevent changes even when you can see it. Use a writable practice case. A visibility tick cannot grant permission.

## What changes

Painting and additive effects can replace other unlocked codes in the same map. Locked regions can also block additions through approved mappings from overlapping masks. Erasing removes only the target code. Changing an associated mask updates its shared views. A separate map can preserve overlapping classes.

**Delete segment** clears that label throughout the map. Remove explicit references in membership subsets before deletion if prompted. Deleting the last label can leave an empty map. Removing the image itself can remove associated data. Use visibility for a temporary comparison.

With focus in the palette, try **Ctrl+Z** and **Ctrl+Y** or **Ctrl+Shift+Z** after a committed edit. After reopening, use your saved baseline. Segmentation Undo cannot recover an overwritten file.

[Check series membership](associations.md) · [Combine maps](combining.md) · [Project recovery](recover.md)
