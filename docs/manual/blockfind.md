# 104.2   Filter cases without losing earlier checks

Use the search field for a case name, segmentation, label, ROI, field or category value. Try **Focus**. Only Case C has that label. Expand the result to see which segmentation matched. Clear the query before testing another condition.

![Figure 348. The filter strip combines state, item type, assignee and a numerical expression. Here Score is a case field.](../assets/manual/b-filter.png)

1. Choose **Saved** under the state filter. Other choices include Unsaved, Ready and Finalized. The filter reflects the current workflow state, including active edits.
2. Use **Image + segmentation** for this study. Other item types include Image, Fusion, Fusion + segmentation and Segmentation only. Restrict by assignee only if assignments exist.
3. After the field exercise, enter **Score >= 2**. B and C qualify. To act on just those cases, first clear prior checks with filters removed, reapply the filter and choose **Select all filtered**. Clear the filter to confirm A remains unchecked.

> Select all filtered **adds** checks. A previously checked hidden row can still participate. If no rows appear, reset every filter, including the geometry queue. Check the spelling and type of any scalar field and whether values are unset.

[Read the tree before using a command](blocktree.md) · [Distinguish case identity from review order](blockorder.md)
