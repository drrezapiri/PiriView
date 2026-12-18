# 153.2   Understand what can stop a workflow

| Policy | Meaning in this implementation |
|---|---|
| missing_target and ambiguous_numbering | The accepted value **stop_for_review** provides no fallback to another named class. The program can detect missing or ambiguous label identity. A unique name does not prove correct anatomical numbering. |
| empty_tissue_prediction | **failure** rejects an empty selected-slice prediction. Also check each component’s empty-result policy. |
| output_adoption | **review_new_owners** requires review and creates separate segmentation entries. |
| scientific_warning | Text up to 4,096 characters. Read and acknowledge before execution where present. Unknown policies can prevent the run. |

**Intermediate storage.** During execution PiriView holds images, label candidates and plane records by port. It can pass the result of a component’s saved cleanup on to selection. Only declared outputs are returned after complete success. A declared plane records source index, geometry, coverage and selection parameters. It is not another editable tissue label.

An intermediate segmentation needed later must be included among the workflow’s declared labelmap outputs. Undeclared intermediates do not become viewer entries. Changing the live case, cancelling or encountering a failed later stage can stop the run without offering partial adoption.

[Execute the exact saved revision](aiworkflowrun.md) · [Recover from a failed stage](aibroken.md)
