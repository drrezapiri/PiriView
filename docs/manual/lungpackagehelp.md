# 66.3   Resolve a blocked operation

After a failed operation, check whether a new row actually appeared. A message about a cancelled job or a changed source does not establish a completed result. Hover over the disabled deletion control to read its reason.

| Message or condition | Recovery |
|---|---|
| Choose a saved package, or create one | Add at least one valid step and save it. Reselect the recipe in Postprocessing. |
| Saved package changed | Reopen the selector and inspect the stored rows. Avoid simultaneous editing. |
| Reference-only segmentation cannot be processed | Check the selected input and permissions. Return to the original editable threshold result. |
| Disable slab for Current slice processing | Choose a matching native image view and turn Slab Off. Record its plane and slice. |
| Original contains unsupported label values | Inspect additional codes. Return to a saved two-class result or generate a fresh one. |
| Protected regions conflict with the eligible defect/normal complement | Review locks and the affected locations. Preserve protected content. Use a valid independent baseline. |
| Case, source or views changed | Recheck the selected case, source and view. Repeat without moving a slice during the job. |
| Step number followed by an error | Inspect that row’s units, size and plane. Check memory and working space. Reapply from the original after correcting the cause. |

**Before deletion.** A selected 3D scene, vessel path, native canvas, derived masked volume or another lung result may refer to a map. Select another 3D source if applicable. Retain dependent objects and their source together. If the selection changed, read the confirmation again before making any decision.

[Package editor](recipe.md) · [Result list](lunglist.md) · [Project storage](lungstore.md)
