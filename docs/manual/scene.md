# 26.3   Select the right source

| Starting point | Route into 3D |
|---|---|
| One image series | Import or create an associated segmentation, or create a reviewed fusion. A plain series alone is absent from Source. |
| One label | Choose its parent segmentation in Source. In the child window use the ticks in Segments. Highlighting a row alone does not isolate a label. |
| Several labels | Tick them within one map. Use [Combine](combining.md) only if a new map is actually needed. There is no stack of independently opened segmentations. |
| Reviewed fusion | Choose the fused series for its base and overlay. This starts with both volumes and a full image face. There are no labels or segmentation heatmap in that scene. |
| Masked volume | Choose the copied map, its eligible derived result or a reviewed masked fusion. Inspect the association before using the image layers. |
| Workspace result | Publish the result to the segmentation list first. Return to Standard Viewer for the same 3D palette. A preview, path, batch row or training job is insufficient. |

The supported route is the palette. There is no separate per-label context action or dedicated open shortcut. The default segmentation view starts from visible labels and an axial middle face, using an eligible image when possible. A restored selection may differ.

**Open test scene** needs no case. It supplies a synthetic volume and surface for a graphics check. Camera and Fit are available. Save PNG is disabled there and the patient-scene tabs are absent.

[Manage the window](snapshot.md) · [Masked results](postscene.md) · [Show inner objects](nested.md)
