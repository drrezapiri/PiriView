# 83.2   Decide exactly what to include

![Figure 291. Expand Draft to inspect two pinned cases and their selected content before publishing.](../assets/manual/c-291.png)

**Whole case.** Check the parent to include the saved case and its assigned fields. Review the counts in **Cases / selected content**. A whole case can contain candidate masks, notes or other content you did not intend to distribute.

**Partial case.** Expand the tree. Check required image rows and complete segmentation objects, with the intended field rows. The selection includes required image dependencies. A mask alone can therefore bring an original image into a package. Individual label subsets are rejected. Select the whole case for ROI content.

For Case_001 choose only Signal and Reference to omit the simulated prediction. Inspect the resulting counts before sharing. For an image-only study verify that no reference map was assumed. The target-role choice is a declaration of intent. It cannot create a missing training label.

If the live case or project definition changes after adding it, publishing may reject the pinned selection. Inspect the change and replace the Draft member explicitly. Never assume that opening a Dataset refreshes its cases from disk.

[Update the Draft](study8303.md) · [Inspect original roles](study7903.md)
