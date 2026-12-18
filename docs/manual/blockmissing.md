# 122.2   Resolve missing starting masks by case

In the example, RefA and TestA are present only in A. RefB and TestB are present only in B. Choosing all four names for a single handout can therefore raise **Missing supplied segmentations**. Read the case list under each name and distinguish starting masks from references.

| Choice | Effect |
|---|---|
| Remove missing cases | Omit affected cases from the generated package. Check how many remain. |
| Proceed without missing segmentations for these cases | Keep cases with the supplied masks that actually exist. |
| Cancel | Return to the allocation and names before committing to a package. |

For the practice pair verify each case has its own Ref and Test. Proceed without the absent cross-case names. A list showing TestA missing from A would need investigation instead. Identically named masks still need a content check.

Record the handout revision. An authorized Administrator can inspect a package through **File → Open Assignment…** with the corresponding project available. Check which images and segmentations are visible. Administrator inspection is read-only. Close it before continuing regular work.

[Create a full assignment handout](blockhandout.md) · [Save reviewer work in the Assignment Workspace](blockreader.md)
