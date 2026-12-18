# 153.4   Transfer a revision and repeat it in Batch

1. Select the original workflow in **AI Models…**. Choose **Export workflow JSON…**. Use an unused name and retain the revision identity. If asked to replace a file, preserve a copy of the prior revision. Export each required ancestor as well.
2. Transfer the reviewed model folders separately. At the destination follow [Tutorial 26](aitransfer.md). Check each required component version and digest. Identical display names are insufficient.
3. Choose **Import workflow JSON…** for revision 1 and import children in parent order. Inspect the selected entry and details before choosing it in inference. A duplicate identity with different content must be reconciled, not silently overwritten.
4. For several cases follow [Tutorial 22](aibatch.md). Map a common original CT role, select the saved workflow and review every checkpoint. A manually fixed index cannot be broadcast as a substitute for anatomical localization.
5. Preserve output names by revision. In the manager select the reviewed prediction for each comparison. Record unsuccessful localizations separately from segmentation failures and manual rejection.

The workflow export carries connections, parameters and policy. It does not carry the training folder, engine installation, source images or weights. A spreadsheet listing model names cannot reconstruct these dependencies.

[Recover from a failed stage](aibroken.md) · [Send one CT to independent models](aiparallel.md)
