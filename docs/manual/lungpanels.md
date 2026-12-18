# 56.2   Know what is ready

Click the image you want to inspect. The selected cell controls the active tool and the preview. Use the workspace palette button to return after looking at Segments or Statistics. Click a section heading to open it. Opening another closes the first. Click the open heading again to collapse it. Scroll in a short panel.

| Section | Prerequisite and next action |
|---|---|
| Volume Selection | Import a CT and second scalar image or choose a reviewed fusion. Load the set. |
| Masking | A loaded fusion and a matching segmentation. Select labels in Mask Volumes… |
| Segmentation | A masked fusion and an eligible intensity range. Use Threshold. AI Inference is a placeholder. |
| Postprocessing | Select a generated perfusion result and a saved package. |
| Quick Perfusion Defect | Select a qualifying two-class result. Expand to calculate. |
| Segmentation Results | Remains below the sections. Only associated inputs and results for this masked fusion appear. |

## Leave and return

1. Finish or cancel the current operation. Select **Standard Viewer** in the same selector to leave. Choose **Lung Perfusion** again. There is no separate lung document window to close.
2. Check all three series names and the selected result. Resume through **Existing Fusion series** if necessary. Reopening the controls can reset the working cutoff.
3. Save explicitly before closing the project or changing cases. Switching workspaces within a case does not save it to disk.

[Load an existing set](reusepair.md) · [Reopen a project](lungproject.md) · [Control reference](../reference/lungkeys.md)
