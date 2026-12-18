# 12.8   Edit, save or remove a pair

## Edit the relationship

1. Save a separate project first. Select a fused cell and choose **Fusion settings → Edit pair alignment…**, or right-click its series and choose **Edit fusion alignment…**.
2. Inspect the current mapping before changing it. Review all planes after a change. Use **Apply pair alignment** only after confirming the result. The exact source pair can be used by other fused views, linked navigation and associated masks. Recheck each affected result.
3. If you see **Sources or alignment changed. Reopen the Fusion window.**, cancel the stale preview and reopen it. Check the pair and repeat the review. Do not assume a previous preview remains valid.

## Navigate and measure

A fusion uses the CT grid. Compare **Ax**, **Cor** and **Sag** or open **Oblique MPR…** for the selected fused cell. Signal and CT retain separate display ranges. A slab can combine samples from different depths in each layer. Return to **Off** to compare a single section.

For a segmentation overlay, verify its CT reference membership and visibility. A PET-only association does not place a mask on the fused CT. Before painting, use a supported native plane and check the active editable label. For measurements verify the source listed in Measure. A CT annotation visible on the fusion may still have only CT statistics.

## Preserve the comparison

**Save Project As…** preserves the recipe, alignment and view state with references to the original images. **Export images and segmentations…** offers the eligible original scalar sources and masks. There is no single scalar checkbox for a blended colour picture. Record mapping, range, opacity and alignment separately when describing a figure.

Right-click the fused entry, choose **Remove series…** and read the impact list. Removing a recipe does not delete original files. Removing a parent can remove multiple recipes. Recheck remaining pair relationships explicitly.

[Removal warning](series.md) · [Layer statistics](pairedroi.md) · [Project check](roundtrip.md)
