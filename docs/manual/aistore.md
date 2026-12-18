# 133.4   Locate the configuration and protect work

The experiment is associated with a specific portable Dataset and its digests. You choose the location indirectly when publishing or opening that version. This is separate from the viewer’s **Save Project** command.

| Example | What it contains |
|---|---|
| Signal.piridataset | Example standalone published package. For versioned storage identify the actual resolved version folder. |
| Signal.piriexperiment.json | Adjacent collection of named configurations and selected identity. The .piridataset suffix is replaced when present. |
| Signal.piridataset.piriview_ai | Example adjacent working tree. Look for experiments, the experiment ID and shared preprocessing. |
| Chosen output directory | Independently selected training destination if the default was changed. Keep this location in the study record. |

**Before moving anything**, finish active jobs, save settings and preserve the package, companions, shared inputs and output directory. Moving a single JSON file cannot reproduce the study. Saved paths may be absolute. Restoring the original layout can be necessary.

If **Save AI experiments** reports a conflict, keep the current work available. Check write access, external edits and competing sessions. Preserve both versions before reopening the correct one. Never overwrite another editor’s changes merely to clear the warning.

[Save, clone, rename and delete](aiexplist.md) · [Assign variables in Preprocessing](aitask.md)
