# 159.1   Choose what to save

| Operation | What you keep | What else you need |
|---|---|---|
| Save Project | A .piriview workspace with committed masks, associations, annotations and saved state. | Referenced images, companion files and application compatibility. |
| Export an image | Numerical image values and supported geometry or a rendered picture, depending on the command. | Use [image export](exportgroup.md) for numerical reuse. A screenshot does not retain voxel values. |
| Export a segmentation | [Native labelmap](writeout.md) or one selected binary mask. | Keep the matching image and label dictionary. Binary export loses the multiclass distinction. |
| Export a table | Recorded measurements or Statistics with the columns provided by that exporter. | Keep the original annotations, calculation scope and project for further edits. |
| Save in Batch | Working project and [case checkpoints](blocksave.md) in managed storage. | Keep the project directory intact. A published [Dataset](blockpublish.md) carries a selected version for reuse. |
| Export a model | The chosen [deployment folder](aiexport.md) with manifest and required artifacts. | Retain the engine separately. Keep the experiment tree to resume training and workflow JSON for linked stages. |

**Before exchanging files**, decide whether the recipient needs an editable case, numerical arrays, a reproducible table or an illustration. Giving someone one of these does not provide the other three.

[158.6   Specialist settings and resets](../manual/workspaceopts.md) · [159.2   Create, duplicate and close a project](../manual/projectcopy.md)
