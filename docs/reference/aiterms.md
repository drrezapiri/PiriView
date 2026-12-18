# AI glossary for research use

| Term | Meaning in this manual |
|---|---|
| Adapter | The code translating a supported model contract into a particular framework call. |
| Augmentation | Temporary changes to training samples, with spatially corresponding supervision. |
| Checkpoint | In training, a saved network state. In Batch, a saved version of one case. Their identifiers are unrelated. |
| Configuration | A planned network and representation, such as 3d_fullres. |
| Dataset fingerprint | A summary used in planning. A file digest instead identifies particular bytes. |
| Engine · environment | The provider that runs a task and the separate interpreter and packages it uses. |
| Fold · ensemble | One fit’s training and validation assignment, and the combination of several fitted predictors. |
| Inference | Applying fixed learned parameters to a compatible new input. |
| Logit · loss | A network score before probability conversion, and the objective optimized during training. |
| Patch · batch | A sampled region of one input, and the set of samples contributing to an optimization step. |
| Port · edge | A typed input or output, and a directed connection carrying data to a recipient. |
| Prediction · reference | A proposed labelmap and the annotation against which it is compared. |
| Revision · digest | A saved version and a content identifier. A matching digest does not establish scientific validity. |
| Workflow | A saved set of components, operations, connections, settings and declared outputs. |

[AI concepts](../manual/aistart.md) · [Workflow design](../manual/aipipeline.md) · [Study record](../manual/aichecklist.md)
