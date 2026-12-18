# 107.5   Resolve a publication failure

A versioned Dataset is a folder. Select its root with **Open Dataset…**. Do not point the command at a case, a ZIP archive or an individual manifest. Select one published row before inspecting or cloning.

![Figure 361. A successful second publication. Inspect each version independently before citing its case count.](../assets/manual/b-published.png)

## Isolate the failed check

- **Case or project changed.** Compare the intended revision with the current one. Remove the affected Draft entry and add its reviewed replacement only if the new revision belongs in the study.
- **Original missing or changed.** Recover the exact source. A file with the same name can contain different voxels. Reopen the working case, check associations and update the Draft if the input truly changed.
- **Published version unavailable.** Restore the complete verified version from backup. Editing the index, moving individual version files or substituting a later revision breaks the historical link.
- **No Draft controls.** Reopen the authorized Batch project and check access. Inspect a published copy separately from editing Draft membership.

Record the Dataset ID, revision, included cases, role decisions and source identities with the experiment. Two folders with the same display name need not contain the same version.

[Create v2 while keeping v1 reproducible](blockclone.md) · [Use a reference snapshot with its sources](blocksnapshot.md)
