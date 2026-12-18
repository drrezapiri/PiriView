# A run, save or export is incomplete

| What you see | Likely cause and next step |
|---|---|
| Run is unavailable | Check actual case checkboxes, roles, saved checkpoints and eligible metrics. A filtered list and a checked set can differ. [Plan a calculation](../manual/blockplan.md) |
| Only some rows completed | Read each reason and confirm saved inputs. Use [resume](../manual/blockresume.md) only for the corresponding job. [Changed inputs](../manual/blockchanged.md) can require a new run. |
| Prediction Statistics does not open | The shortcut inside inference may address older selection controls. Use the [Batch manager route](../manual/blockpredstats.md) with the intended accepted predictions. |
| Save As is disabled | Check assignment or Batch status. Save through the owning session. Do not open a managed checkpoint as a standalone project. [Project controls](../manual/projectcopy.md) |
| A table cannot be written | Close a locked workbook, use a fresh writable destination and confirm disk space. Read [export limits](../manual/blockexportcheck.md). Exports cannot invent values missing from a retained run. |
| The desktop is slow or memory is exhausted | Decoded arrays can be much larger than compressed files. Save first and close unrelated work. Check [3D capacity](../manual/capacity.md) or [model memory](../manual/aihelpmemory.md). Altering image spacing changes the study. |

[All symptoms](problems.md)
