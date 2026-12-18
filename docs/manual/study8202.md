# 82.2   Find cases and preserve review order

Read the tree from left to right. **Item name** includes expandable content. **Type** distinguishes the item kind. **Segmentations** and **ROIs** count objects, not nonempty labels. **State** reports workflow status. **Assigned to** summarizes recipients. Expand children to inspect original bindings, maps, labels and associated records.

Combine filters. A case must pass each active condition.

| Control | What to enter |
|---|---|
| Search | A case-insensitive fragment of a case, segmentation, label, ROI, field or category value. |
| All states | Unsaved, Saved, Ready or Finalized. |
| All types | Image, Image + segmentation, Fusion, Fusion + segmentation or Segmentation only. |
| All assignees | Choose an available recipient. |
| Scalar | A defined scalar name and one comparison, for example Score >= 2.5. Use =, >, <, >= or <= with a signed decimal. |

Unknown fields, missing values or malformed expressions can leave an empty view. Clear the scalar field and geometry filter before concluding a case was lost.

Click a header to sort. Check the direction. **Save order** persists an intended arrangement. **Move up** and **Move down** move the highlighted case in saved order. Review and Statistics use catalogue order, so verify after reopening.

[Create a field](study8203.md) · [Review cases](study8101.md)
