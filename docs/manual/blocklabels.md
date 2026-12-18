# 104.5   Add and edit saved labels across cases

**Exercise · Add a blank region without drawing it.** Use disposable copies of cases A and B in a practice project. End active Review and check those two case parents. Choose **Labels… → Add blank label…**. Enter **Boundary check**.

![Figure 350. Choose a saved label action from the Labels menu.](../assets/manual/b-labels.png)

![Figure 351. Select the destination separately for every case before confirming.](../assets/manual/b-blank.png)

1. For A choose **Existing** and the exact destination map. For B choose **Create a new segmentation**. With several possible images, choose its reference. Every selected case needs an image.
2. Choose a colour and accept. Expand each destination. A blank label supplies a name and display identity before any voxels are drawn. Inspect skipped duplicates and failures case by case.
3. Clear whole-case checks. Check only Boundary check in each case. Use **Rename label…** or **Set label color…**. For these actions target one label per case. Avoid selecting both maps just because their label names match.
4. Use **Toggle label lock** after inspecting the current locks. A toggle reverses each current setting. Mixed starting states can produce mixed final states.

## Before deleting

**Delete label…** removes the selected label and its voxels from the new revision. Confirm only after verifying the affected cases, label codes and counts. Check the resulting Saved revisions and repeat review where relevant.

> For a different drawing, add a separate map. For a spelling correction, rename the label. Replacing the complete segmentation to change a name risks changing unrelated regions.

[Revise an existing case without duplicating it](blockstructure.md) · [Define a field and record one value per case](blockfields.md)
