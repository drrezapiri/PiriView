# 62.2   Read a flashing preview

**Lung exercise 11 · Test the boundary without creating labels.** Continue on Study Signal at Ax 29 with Threshold open.

1. Check **Preview**. Try 15, 20 and 25. Pause after each adjustment. Inspect the larger ring and the smaller round focus. Move through neighbouring slices. A slice without low values can remain clear.
2. Select the background or overlay view to inspect its mapped location. The temporary defect colour is yellow in the active viewport. The class mask is mapped to the displayed plane. A rendered pixel count is unsuitable for quantification.

![Figure 221. Yellow phases at 15, 20 and 25. In this series earlier generated labels can remain visible underneath the temporary colour.](../assets/manual/l-preview.png)

3. Uncheck Preview to clear it. Leaving the active threshold controls can suspend it. Return to 20. Only **Segmentation generation** commits a new map. There is no separate Accept step for this tool.

A short timer waits about 25 ms after changes before refreshing. Flashing alternates approximately 250 ms on and 250 ms off. Processing and drawing can add delay. The off phase lets you see the underlying image. If flashing is uncomfortable leave Preview unchecked.

If nothing appears, select one of the loaded three images, restore valid geometry, wait for the range and inspect another slice. Recheck the cutoff before generating.

[Exact rule](ties.md) · [Generate labels](lungmake.md)
