# 78.3   Attach two masks to one image

**Batch exercise 5 · Build Signal study.** Start in the empty one-channel project. Use the three files from [the folder lesson](study7701.md) for each visit.

1. Choose **Add items… → Add image + segmentation…**. Open Signal, Reference and Prediction together for Case_001. Keep their sidecars in place.

2. Set Signal to **Image**. Set both maps to **Segmentation only**. In each **Primary reference** select Case_001_Signal.nii.gz. Edit the proposed name to Case_001.

3. Select the parent, **Preview and confirm**, inspect several slices, then **Confirm proposal**. Verify exactly one Ready item and choose **Add ready (1)**.

4. Repeat separately through Case_012. Resolve each proposal before starting the next.

![Figure 272. The left pane binds both maps to Signal. Check the image name on each row.](../assets/manual/c-272.png)

**Check.** Expect 12 cases, 12 original images and 24 segmentations. Three separate cases for one visit usually means misclassified roles or standalone references. Correct the draft before adding. For an already saved case use [structural editing](study8102.md).

[Read the preview](study7804.md) · [Check the result](study8201.md)
