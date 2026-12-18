# 150.1   Match subjects, visits and labels

**Tutorial 23 · Compare with an independent reference.** Use the supplied simulated masks in **Batch/Cases**. Load the [Signal study](study7803.md) before beginning. For real research freeze the deployment first and use untouched cases with independently prepared references.

1. Select the intended saved cases in the Batch manager. For imported masks use **Statistics… → Statistics… → Segmentation comparison**. For accepted predictions use **Statistics… → Statistics on accepted predictions…** and review the proposed pair.
2. Match case, visit, geometry and checkpoint. Choose Reference under **Reference segmentation** and Prediction under **Comparison segmentation**. Avoid selecting an edited copy as the raw output.

![Figure 477. Detail from the saved simulation in Chapter 89. Each pair belongs to one case.](../assets/manual/a-pairinput.png)

3. Choose **Map labels…**. Retain Core against Core. For 002, 010 and 011 use value 7. In 011 match Focus to Core after confirming its meaning. Enter **Core** in **Cohort group**. Exclude unrelated Branch pairings.
4. Keep all ten **Reported metrics**, set **Surface Dice tolerance for this run** to 1 mm and review pair overrides. Enable pooled overlap. Check 12/12 mapped before **Run selected cases**. Alternatively read the supplied Comparison.xlsx without starting a calculation.

[Recover and review cases individually](aibatchretry.md) · [Interpret errors in the correct direction](aioverlap.md)
