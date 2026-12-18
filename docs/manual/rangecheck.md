# 17.2   Test a threshold on one slice

**Exercise 4 · See what passes.** Start with empty Isolate on Field, axial image 17. Verify that no other label is active. Each trial starts empty.

1. Choose **Semi-automatic → Threshold · slice / 3D**, **Current slice**, **Add**. Use 0 to 220 and **Apply slice**. Inspect the 1,748 additions. Undo once.
2. Enter 101 to 102. Apply again. Neither circle falls in range. Read the zero-change message. Do not undo a zero-change trial or you may reverse an earlier edit.
3. Enter 98 to 102. Apply again. Expect 317 pixels in Sphere and 113 in Satellite. Together they occupy 430 mm² in this plane.

![Figure 69. From left to right, an overinclusive range, an empty result and both value-100 objects. Turquoise indicates additions.](../assets/manual/limits.png)

![Figure 70. The suitable range at left and the empty selection at right. Check the change count.](../assets/manual/rangecontrol.png)

If only one circle is wanted, tightening an interval around 100 will still include both. Undo and [place a seed](seedplane.md). If a prior broad selection remains, a narrower Add will leave the old additions in place. Undo back to the baseline or use a clean map.

[Prepare Field](lab.md) · [Extend through more slices](rangelab.md)
