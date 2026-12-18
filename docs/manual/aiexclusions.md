# 130.6   Recognize unusable training cases

| Observation | Decision before fitting |
|---|---|
| Complete positive | At least one relevant structure is present and the annotation is complete. Confirm label coverage. |
| Complete negative | A reviewed absence may be a valid empty reference. Keep label definitions. Confirm that absence is intentional. |
| Unspecified | The application can accept this state. Inspect every map and record how completeness was established. |
| Missing or partial | Exclude the case explicitly from the teaching cohort. A blank drawing on unreviewed slices cannot represent a complete negative. |
| Prediction | An unreviewed proposal cannot serve as reference. AI-origin targets require explicit reviewed-correction status. |

Check that every training partition has positive examples of every selected class. A nominal label entry with no occupied voxels supplies no positive examples. Correct a rare-class split by revisiting the cohort or reducing K. Document any change before continuing.

![Figure 431. Actual task warning from the repeated comparison masks in Batch/Cases. Use AI/Development for the training design.](../assets/manual/a-notice.png)

**Why this can happen with different filenames.** Preparation compares decoded channels and nonempty references across partition memberships. Renaming or recompressing files does not remove duplicated content. Investigate identity and keep related records together. Never add noise solely to circumvent a duplicate check.

[Define foreground and background](ailabels.md) · [Recognize the four folder layouts](aifolders.md)
