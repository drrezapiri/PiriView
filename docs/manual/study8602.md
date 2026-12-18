# 86.2   Choose the right source of settings

| Control | What to expect |
|---|---|
| Statistics preset | Source-specific defaults or a Statistics preset in the current archive. Verify scope, axis and metrics after changing it. |
| Use palette settings | Copies supported native scope, slices, first binding’s measures, histogram settings and clinical options. Batch role and label choices stay separate. |
| Open calculation preset… | Reads reusable JSON including ordered roles, label settings, scope, axis, indices, explicit metrics or automatic mode, options, bins and any stored preset. Exact case bindings are omitted. |
| Use saved run settings | Reads a recorded quantitative plan. Explicit selections require compatible cases, checkpoints, segmentation IDs, label names and values. |
| Open export preset… | Applies file format, layout, tables, optional columns, names and metric selection to recorded output. |

**Edit** by opening a preset, changing the controls and saving under a new filename. Reusing the same name requires replacement confirmation. Deleting a preset file in your file manager removes that reusable copy. There is no Batch preset deletion button. Use regular JSON files of the correct kind, up to 1 MiB.

A captured plane or ROI cannot be transferred between patients by copying settings. Comparison settings require a new comparison to change the pairs. A saved run retains its own settings despite later edits to JSON.

[Repeat an analysis](study10101.md) · [Export controls](study9701.md)
