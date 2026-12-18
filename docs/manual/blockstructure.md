# 104.4   Revise an existing case without duplicating it

**Practice in a separate project.** Register SignalA and RefA alone. End active Review. Highlight the saved case, choose **Item actions… → Add segmentation(s)…** and select TestA. Review its primary reference and geometry. Inspect the preview and choose **Save new revision**. Expand the case. Expect two separate maps.

![Figure 349. Item actions change the structure of the highlighted case.](../assets/manual/b-items.png)

| Action | Decision before saving |
|---|---|
| Add image… | For a segmentation-only item, supply one image and check every map. All must retain their native grids. |
| Replace segmentation… | Choose the exact existing map and a single replacement. Check native canvas compatibility. Replacing Ref would invalidate the two-reader exercise. |
| Add fusion image… | An item with one original supplies the Base. Select a distinct Overlay and review the alignment. Confirm mask ownership. |
| Break fusion | Review the split into separate source items. Each mask follows its primary image and each ROI follows its source. Unresolved ownership or inseparable evidence can prevent a split. |

Open **Review geometry…** for uncertain primary references. Use Base or Overlay explicitly on a fused case. Cancel if the intended reference is absent. A newly added segmentation remains separate even if its label names match another map.

> Structural actions use a private draft and verify the saved source again. If the case changed, reopen it and review the action afresh. Some legacy multi-image structures restrict image and fusion changes.

[Distinguish case identity from review order](blockorder.md) · [Add and edit saved labels across cases](blocklabels.md)
