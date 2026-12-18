# 152.7   Adapt a definition to installed components

**Continue Tutorial 27.** Work on copies outside the managed registry. Use exported single-stage definitions to obtain the exact installed component references. A researcher unfamiliar with JSON can request a prepared definition from the model provider and inspect it against the same steps.

1. Start a new family with a unique workflow_id, revision 1, null parent and descriptive display_name. Preserve the schema fields. Copy a compatible input declaration from the reviewed export.
2. For each learned node use a unique node_id, **model.infer**, operation_version 1, the exact component object and empty parameters. Keep full digest strings. Adapt the [edge table](aiedges.md) to actual port names. Add the selector only when a compatible plane model requires it.
3. For each retained map give a distinct output name, kind, spatial dimension, required flag and source. If removing a stage, remove or reconnect all dependent edges and outputs. Change dependencies to change computational order. Reordering the list alone cannot reverse a dependency.
4. Save as a new JSON file. Choose **Import workflow JSON…**. Confirm revision, parent and pinned packages. Read any error for its node or edge. Correct the external copy, preserving the prior working definition.

Importing stores a configuration. Execution still requires a runnable engine and eligible model files. Do not use the example package names as substitutes for your registrations.

[Replace components without changing history](aiversion.md) · [Execute the exact saved revision](aiworkflowrun.md)
