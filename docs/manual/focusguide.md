# 157.3   Edit, copy and undo in context

| Where the focus is | Action and consequence |
|---|---|
| Series thumbnail | Right-click and read the available source actions. Before **Remove series…**, inspect dependent fusions, masks, paths and measurements. Original files stay on disk. [Read the list](series.md). |
| Image in Batch review | On an eligible original orthogonal view use **Copy slice metadata**. A disabled action can explain why in its tooltip. Paste the complete record in the correct [Text field](aislices.md). |
| Segmentation | Select a label, not its parent. Esc can abandon a pending gesture. Ctrl+Z first handles a pending Smart seed when applicable. Otherwise it acts on segmentation history. Ctrl+Y or Ctrl+Shift+Z redoes a supported edit. |
| Measurement | Select the annotation before Delete or handle editing. Use [the measurement editor](edit.md) to distinguish annotation changes from mask edits. |
| Results table | Select the intended cells before Ctrl+C. The clipboard follows display precision. Use [an export](resultswindow.md) for numerical reuse. |
| Help or text entry | Select text to copy. Finish editing a field before sending navigation or drawing shortcuts. |

Undo is scoped to the current editor. It cannot retrieve a replaced export, undo a completed project transfer or restore every dependent object after removing a series. Preserve a new project copy before a destructive change.

[General controls](../reference/shortcuts.md) · [Segmentation inputs](../reference/editing.md) · [Image gestures](gestures.md)

[157.2   Recover space for the task](../manual/mosaics.md) · [158.1   Set the theme and locator colours](../manual/prefdisplay.md)
