# 45.4   Recognize a view that is still updating

Return to the 17-point Tortuous route. In Stretched increase the field and zoom into a bend. Compare the labelled arc range, the displayed FOV and the path controls. The arc length can stay unchanged while the valid image footprint changes dramatically.

![Figure 179. The 100 mm request exposes areas of empty source coverage. Grey points are displayed for context where a unique inverse mapping is unavailable.](../assets/manual/v-handles.png)

| Readout | What to do |
| --- | --- |
| Interactive preview | Release the control. Wait for full quality before measuring or moving an anchor. |
| Updating… | The new surface is pending. Wait for the marker to match the new image. |
| Unavailable — showing previous reconstruction | The visible image belongs to the previous request. Read the status, undo the change or restore the original view. |
| bounded display | Inspect the reported mm per pixel. Reduce field width or choose a shorter path for finer sampling. |
| FOV and a requested value | The effective field differs from the stored request. Record the effective value after changing angle. |

For a grey handle use the original slice. If the view changes after switching modes, check angle, displayed fit and field again. Changing CPR mode resets zoom and pan. Projected keeps the earlier slab preferences but displays Thin.

[Edit the original](fixpoint.md) · [Widths](fieldlimits.md)
