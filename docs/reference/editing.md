# Segmentation shortcuts and glossary

## Focus and gestures

Keep the tool palette focused for editing shortcuts. Finish typed values first. Click the intended viewport before drawing. The active tool controls the meaning of the next click.

| Input | Effect |
|---|---|
| Click or left-drag with Brush or Eraser | Dab or stroke on one plane. Release to commit. Esc cancels a pending gesture. |
| F2 on the selected child | Rename the segment. |
| Delete in Segmentation | Request label deletion. In the magnetic key editor check the selected key instead. |
| Ctrl+Z | First undo a pending Smart seed when applicable. Otherwise undo a committed segmentation action. |
| Ctrl+Y or Ctrl+Shift+Z | Redo an undone segmentation action. |
| Click with Pick seed | Add a preview seed when active. With immediate growth the click applies an edit. |
| Ctrl-click or Shift-click in Elements | Select additional rows or a contiguous range. Double-click to locate. |
| Ctrl+C in a results table | Copy the selected cells at display precision. |

## Words used in the exercises

**Membership** links a mask or subset of its labels to an image. The **reference** anchors coordinates. **Connectivity** defines which neighbours can join a path. An **element** is one connected piece. An **island** is a component, often a small separate one.

**Extent** limits where an operation can act. **Coverage** describes where an image can supply samples there. **Finite** excludes infinity and NaN. **NaN** represents a missing numerical value in a masked image. **Provenance** records where a result came from. A **preset** stores settings. A **snapshot** records a result at a particular time.

[Main shortcuts](shortcuts.md) · [Glossary](glossary.md) · [Practice sequence](practice.md)
