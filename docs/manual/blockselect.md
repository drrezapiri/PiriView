# 107.1   Choose exactly what to carry forward

**Goal · Prepare a portable three-case version without changing the working cases.** End Review. If the manager offers to save active work, resolve it before selecting a revision. Clear filters and check A, B and C completely.

## Predict the contents from the checks

| Checked content | Consequence |
|---|---|
| Whole case | Includes its saved scientific content and assigned case fields. Use this route for ROI evidence. |
| Image or complete segmentation | Requests a subset. A mask can require associated images. A fusion can require both original sources. |
| Part of one segmentation | An individual label subset does not define a portable map. Check the whole segmentation. |
| Fields alone | Metadata needs scientific content. Select the corresponding case, image or segmentation as well. |

Try unchecking TestA while retaining RefA. Inspect the parent state. A subset can be refused if it would separate saved measurements or Statistics evidence from their sources. Restore the whole case before proceeding.

**Create Dataset…** opens the selection review. A saved case can enter this versioned workflow before final approval. Review status and target role carry different information. For this exercise, confirm that all cases are Ready and that the two maps per case are intentional.

> A portable Dataset is a selection for reuse. To continue editing a full project with its working history, use the separate Portable project command.

[Decide whether a repair is justified](blockrepair.md) · [Name the Dataset and review target roles](blockroles.md)
