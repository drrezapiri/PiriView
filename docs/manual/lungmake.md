# 63.1   Create a two-class result

**Lung exercise 12 · Commit the classification.** Use editable Study Signal with Sides selected when masking. Complete [exercise 10](lungcut.md) at 20.

1. Check the loaded series names and last accepted cutoff. Click **Segmentation generation**. Preview clears. Watch **Generating perfusion segmentation**. Let it finish without replacing sources or switching workspace.
2. To abandon a running job use **Cancel** when available. Wait for cancellation before retrying. A cancelled or stale job should publish no partial result.
3. Select **Lung perfusion** under **Segmentation Results**. Inspect the full stack. Expect red Perfusion defect (1, RGB 220/60/70) and green Normal perfusion (2, RGB 50/200/140).

![Figure 222. A classified slice and the associated anatomy, copy and new perfusion entry.](../assets/manual/l-classes.png)

The labels partition the valid centres. No position has both codes. Here 3,565 red plus 76,507 green cover both lungs. The rest of the grid stays zero. With Partial, some selected anatomy remains unclassified.

If generation is unavailable, check [access, triplet and range](lungrangehelp.md). If the sources changed, reload, review and generate again.

[Manage repeated runs](lunglist.md) · [Calculate the fraction](lungquick.md)
