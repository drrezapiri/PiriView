# 152.2   Read the two-model teaching definition

Open **AI/Design/l3.workflow.json** beside **l3.package-draft.json** in a text editor. These files are teaching metadata. The anatomical names illustrate the wiring and are unrelated to the shape images.

| Field | What to read |
|---|---|
| format, schema_version, kind | piriview.ai, 2.0 and workflow. Preserve JSON value types, including the version string. |
| workflow_id, revision, parent_revision | lumbar_body_composition, 1 and null. Later revisions need their existing parent. |
| display_name | Human-readable title. It can change without altering the identity of the family. |
| inputs, outputs | One original CT input. The outputs are vertebrae, selected_plane and tissues. Read each source under **from**. |
| nodes | localize uses lumbar_localization. select applies geometry. segment uses body_composition. Both learned components here belong to the same package version. |
| edges | Four connections, traced on the next page. |
| parameters, policies | Named values exposed for editing plus rules and assumptions governing execution. |

A component reference includes package_id, model_version, component_id and package_sha256. An unresolved digest is null in these examples. Import can bind an installed matching version after inspection. A declared digest must match. Null is never permission to execute arbitrary bytes.

[Begin with a one-component workflow](aicreate.md) · [Wire the locator to a second model](aiedges.md)
