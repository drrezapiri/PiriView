# A view, contour or value looks wrong

| What you see | Likely cause and next step |
|---|---|
| Scrolling moves only one view | Inspect plane orientation, [Sync settings](../manual/sync.md) and chain membership. Different spacings can leave the nearest section unchanged. |
| Coronal or sagittal is unavailable | Check that a suitable spatial stack is loaded. A single section cannot supply a full MPR. [Plane requirements](../manual/grid.md) |
| Fusion appears doubled | Check visit, layer order, common coverage and [alignment](../manual/alignment.md). Reopen the selection if a source changed. Do not assume equal matrix sizes indicate registration. |
| Paint leaves no mark | Select an unlocked child on the correct source. Check visibility and permissions. Return to a supported native view. [First stroke](../manual/paint.md) |
| Growth crosses a narrow bridge | Inspect neighbouring slices. Undo or discard, then refine the seed or bounds. Compare [Smart modes](../manual/fourways.md) before accepting. |
| A result is blank | Inspect the chosen label, scope, finite samples, calibration and captured slice. [Input availability](../manual/statinputs.md) distinguishes no coverage from a measured zero. |
| A value changes between views | Compare the numerical source, slab and sampling position. The displayed window alone cannot explain a change in the same stored ROI. [Sampling](../manual/sampling.md) |

[All symptoms](problems.md)
