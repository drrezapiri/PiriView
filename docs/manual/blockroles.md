# 107.2   Name the Dataset and review target roles

Set **Dataset name** to Block study dataset. Enter **blocks** for **Dataset ID**. Use a short stable identifier. Inspect the case names and review state one row at a time.

![Figure 358. The portable selection review assigns a role per case. Both maps here are synthetic human-style annotations.](../assets/manual/b-dataset.png)

| Target role | Intended interpretation |
|---|---|
| Reference annotation | A source annotation accepted for the intended reference use. Select Ref alone for a reference-only study. |
| Reviewed correction | A reviewer has corrected or assessed a derived result for that purpose. Keep its origin and limitations. |
| Prediction only | A model output retained as a prediction. Do not silently promote it to an independent reference. |

Check **I reviewed the selected content and target roles**. Choose **Continue…** and supply a new **Blocks.piridataset** destination under an existing folder. Keep the two reader maps distinct when later assigning Reference and Comparison.

> AI-origin content can block Reference annotation. A partial mask does not establish absence outside its coverage. Neither the role nor the checklist fills missing slices.

[Choose exactly what to carry forward](blockselect.md) · [Publish and inspect the first version](blockpublish.md)
