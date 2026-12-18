# 75.1   Which object will I measure?

A **series** is an image volume, for example one reconstruction. A **case** groups the saved images and annotations you intend to review together. Decide what a row means before importing. If subjects have repeated examinations, use an examination per case and a stable patient/group ID across visits.

![Figure 261. Data flow diagram. Each branch starts from saved content. The statistics branch can run before a portable version exists.](../assets/manual/c-261.png)

One **channel** binds an original image to a role such as ct. A **segmentation** is a map on a spatial grid. Integer values identify **labels** within that map. Two segmentations can describe the same structure with different values. In comparison the Reference is the designated standard. The Comparison is the candidate.

A manual Batch project holds the catalogue. A **checkpoint** records one saved case revision. A **Dataset** can collect chosen content for reuse. A **snapshot** fixes those inputs. A calculation preset supplies settings, a job pins inputs and records work, and exported tables present selected results.

[Pick a workspace](study7502.md) · [See the practice data](study7503.md) · [30 exercises](../reference/batchterms.md) · [Shorter study in Blocks](blockstudy.md)
