# 87.4   Separate an empty slice from an error

The entry fields accept 1 through 100,000. The actual limit depends on the selected native mask dimension. A reversed range is invalid. The same valid form can still exceed one case’s grid.

1. In a separate practice run, choose the axial range 5 through 20. Use the same two metrics as [exercise 14](study8702.md).

2. Inspect **Cases → Reason**. Most masks have 36 × 28 × 20 positions. Case_005 has 34 × 30 × 18. Its requested end lies outside the mask.

![Figure 301. This replay completed eleven cases. Case_005 failed with “Slice range is outside the original mask grid”.](../assets/manual/c-301.png)

3. Start a **new** calculation with a meaningful common interval such as 5 through 7 for these phantoms. Verify 12 successful cases. Retrying the first job cannot change its settings.

Inside the grid a slice can be empty, for example slice 1 in Case_001. Check Region positions and the reason on Mean. Never replace a failed case with an artificial empty slice. Do not trim real cases silently to a common index count.

[Handling job failures](study9403.md) · [Eligibility by scope](study8604.md)
