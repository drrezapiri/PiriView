# Synthetic model and workflow examples

These are schema illustrations. No trained models or patient data are included. The two example packages deliberately lack resolved artifacts. Preview them without executing them. To try the workflow importer with an authorized matching package, import revision 1 before revision 2. See the [registry guide](../MODEL_REGISTRY.md).

| File | What to inspect |
| --- | --- |
| [trachea.package-draft.json](trachea.package-draft.json) | Single component, scientific unknowns and independent capability declarations |
| [l3.package-draft.json](l3.package-draft.json) | Two named nnU-Net components with distinct ports, labels and coverage |
| [l3.workflow.json](l3.workflow.json) | Typed localize, select slice and segment graph with exact version references |
| [l4.workflow.json](l4.workflow.json) | Revision 2, parent 1, same package reference and changed target. L3-training warning retained |
| [multi-output.example.json](multi-output.example.json) | Synthetic image-plus-mask input with category and scalar outputs |
| [paired-training.example.json](paired-training.example.json) | Patient grouping, distinct target completeness and a rejected leaking split |

Package drafts deliberately use null path/size/hash/runtime fields: actual artifacts
were not attached. A draft can pass preview checks but must fail resolved-package
and RunRequest validation. Workflow package digests remain null until installations
are resolved. Null is never an execution wildcard. The two `*.example.json` files
are explanatory fixture wrappers, not schema-2.0 record kinds.

Resolve and verify all artifacts before constructing an executable package.
