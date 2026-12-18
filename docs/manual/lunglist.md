# 63.2   Keep the intended result selected

Use **Segmentation Results** to select a map associated with the loaded masked fusion. Hover over an entry for its name, category and identity. The general Segments palette can show additional maps. Visibility there remains authoritative.

| Entry | Meaning |
|---|---|
| Anatomical source | Original segmentation used for masking. |
| MASK-01 copy | Independent copy on the derived reference. |
| Perfusion | An independent threshold run. Repeated runs can share a name. |
| POST PROCESS | New result with its own labels and recorded parent and steps. |

1. Select the result and choose **Edit…**. Expand its label tree. Toggle each class separately. Hiding green exposes red but leaves both counts intact.
2. Save first. On a practice copy erase one interior red voxel with a one-voxel footprint and no other changes. The expected counts become 3,564 and 76,507. **Undo**. Replacing that voxel with green instead would keep 80,072 classified.
3. Move Cutoff to 20.5. The old map still has its committed codes. Generate again to obtain a separate map with 4,067 low voxels. Record an identity before exporting either one.

**Delete Result…** is restricted to a removable independent POST PROCESS map. Check dependencies and the confirmation. It removes all its labels irreversibly. For an ordinary generated map inspect the [palette removal controls](tree.md) and any reference restrictions. Do not delete the anatomical input to clear a displayed overlay.

[Current counts](quickedge.md) · [Package removal](applylung.md)
