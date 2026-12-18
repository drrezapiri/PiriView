# 108.2   Verify an imported copy and preserve results

For a project with team members, inspect the account table during import. Confirm each role, case count and receiving identity. Resolve conflicting roles before **Use matches**. A suggested match uses the global account identifier. **Leave unassigned** omits that member from the active team of the copy.

![Figure 365. A two-case assignment matched to Reader. Confirm the account independently before applying it.](../assets/manual/b-matches.png)

## Preserve comparisons before transfer

1. On the original installation, select each [retained comparison](blockhistory.md) that matters. Use **Export run… → CSV package**. Check the [cohort and label mapping files](blockmatchout.md). Keep the original project and original images.
2. Transfer the portable folder intact. Choose the folder itself at import. Use a new destination. Verify the case count, original images, masks, review history and account allocations.
3. Reconcile results separately. The three-case exercise retained three comparison snapshots in the original project. Its imported portable copy contained the three cases but none of those cohort snapshots.

> A portable project can include job records without every frozen comparison summary. Keep exported results beside the study archive. A new calculation in the imported copy is a separate run.

[Move a complete Batch project](blockportable.md) · [Start from the three saved cases](batchcalc.md)
