# 58.3   Detect a plausible but displaced map

**Alignment challenge.** Repeat exercise 4 in a fresh case with Shift replacing Signal. Keep Thoracic and Sides. Use identical display limits. Shift has the same header but the writer moved its samples nine columns towards patient left.

1. On the central axial view inspect the outside margin and the space between lungs. Toggle the overlay. Look for an uncovered crescent inside one edge and colour extending beyond the opposite edge.
2. Open **Show manual alignment controls**. Enter −9 in **X · left (+), mm**. Leave Y, Z and rotations at zero. Compare the borders again.

![Figure 209. Matched Signal, displaced Shift and Shift after −9 mm. The correction recovers the central outlines. Coverage at the extreme edges can still differ.](../assets/manual/l-shift.png)

3. Use **Reset to original coordinates** to reproduce the displacement. **Cancel** this demonstration. Resume the unshifted Signal for measurement.

X increases leftward, Y posteriorly and Z towards the head. Translation limits are ±5,000 mm. **Rotate X**, **Rotate Y** and **Rotate Z** act about the CT centre within ±180°. Arrow steps are 0.5 mm or 0.5°. CT stays fixed. These adjustments cannot correct deformation or recover missing coverage.

If you see “Sources or alignment changed. Reopen the Fusion window.” reopen with current sources, repeat the review and confirm again. No automatic registration established the correction here.

[Manual adjustment](alignment.md) · [Spatial checks](lunggrid.md)
