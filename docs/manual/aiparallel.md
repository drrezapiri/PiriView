# 154.1   Send one CT to independent models

Open **AI/Design/shared.workflow.json**. Consider a synthetic study whose acquisition covers both target regions. The supplied package drafts describe a lumbar locator and an airway model. This is a wiring example only. Real input coverage and intended use would have to suit both components.

![Figure 485. Explanatory diagram. Both learned nodes receive the original volume. The executor still runs one ready node at a time.](../assets/manual/a-parallel.png)

1. Compare the two image declarations in the package drafts. Both request one 3D CT channel in HU. Follow input.image to localize.image and airway.image.
2. Follow localize.labels to vertebrae and airway.labels to trachea. Both outputs are 3D labelmaps. Keep distinct names even if both use class value 1.
3. With real compatible packages, adapt the definition using [the import procedure](aistructure.md). Inspect both masks on the original. Use independent label groups in [Statistics](blockpredstats.md).

The airway model never reads the lumbar mask. A missing target region in the field of view is a reason to reconsider the study. A workflow with two independent branches still needs all its stages to succeed for joint review.

[Transfer a revision and repeat it in Batch](aishare.md) · [Build a localization and measurement study](aidependent.md)
