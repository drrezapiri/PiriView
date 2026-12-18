# 57.2   Reload a reviewed fusion

**Lung exercise 3 · Restore the correct inputs.** Start with Review Signal from [exercise 2](lungpair.md) in the same case. Leave the source volumes available.

1. Choose **Existing Fusion series**. Open **Fusion series** and select Review Signal. Read the name carefully if there are also masked versions.
2. Click **Load Volumes**. The stored fusion supplies its own background, overlay and alignment. The three views load together without another manual review.
3. Verify Thoracic and Signal on image 29. Later, repeat with Study Signal from [exercise 8](lungmask.md). Check for the Masked base, Masked overlay and associated results.

![Figure 206. The original choice and a later restored masked set. A result list belongs to the loaded set.](../assets/manual/l-reuse.png)

## Replace without confusing the results

Changing a dropdown prepares a selection. The displayed triplet changes on a successful load. **Cancel** in the Fusion window leaves the previous set available. A new combination does not transfer classifications or recompute them on a new grid. Independent segmentations can remain in the project while disappearing from this filtered list.

If an earlier result seems lost, inspect the Segments palette and reload its exact masked fusion. A newly made pair with similar names has a different identity. Check source availability before rebuilding it.

[Project checks](lungproject.md) · [Result identity](lunglist.md)
