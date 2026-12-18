# 150.4   Export a comparison for another researcher

**Tutorial 24 · Preserve the evaluation.** Use the saved simulation from Tutorial 23. The example pair **Batch/Examples/Comparison.xlsx** and **Comparison.zip** shows the two export formats.

![Figure 479. The first four rows of the earlier twelve-case exercise. The small shifted object in 003 warrants visual inspection.](../assets/manual/a-rowdetail.png)

1. In **Per-case comparison** examine each class, missing reason and effective tolerance. Open **Cohort summary**. Read the contributing count per metric and group. Compare the supplied pooled Core Dice of 0.665625 with the individual values.
2. Choose **Export run…** on the intended comparison. Use the file-type picker for Excel or CSV ZIP and a new writable name. Repeat for the second format if needed.
3. Open results.csv with cases.csv, label mapping.csv and cohort summary.csv. Keep provenance, dictionaries, frozen configuration and manifest. Import IDs as text and retain blanks.

Pooled Dice uses summed counts and gives large objects more influence. A mean of per-case values weights each contributing case equally. Preserve both interpretations. If an output is missing inspect the recorded plan and status. Re-exporting cannot recover an uncalculated metric. Report model failures separately, including cases excluded before scoring.

[Interpret millimetres and missing structures](aisurface.md) · [Distinguish a workflow from an ensemble](aipipeline.md)
