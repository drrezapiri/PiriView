# 39.5   Spread a correction along the path

Select a visible completed path in **Pathlines**. **Precise** moves a single anchor. **Flexible** applies part of the displacement to nearby anchors. Distance is measured along the path. Two limbs that touch on screen may be far apart along it.

![Figure 159. Flexible exposes Influence Radius. Manual adds a slider and a millimetre field.](../assets/manual/v-flex.png)

**Automatic** finds the third available neighbour on each side, or the end if closer. The radius is 1.2 times the larger arc distance, with a 0.001 mm floor. Short paths can move at both ends.

**Manual** starts at 10 mm. Enter 0.001 to 1,000,000 mm with three decimal places. The slider has 1,000 intervals and covers the useful local range up to path length. Its lower limit is one tenth of the shortest positive gap, bounded to 0.001–0.1 mm. A value beyond the slider range can move most of the path.

At half the radius an anchor receives half the movement. At or beyond the radius it stays fixed. The weight falls smoothly as 1 − 10t³ + 15t⁴ − 6t⁵, where t is the fraction of radius up to 1.

Test a small drag near a bend. Reduce the radius if an endpoint drifts. For an abrupt kink increase it or undo and edit just the offending point. This setting acts on a drag and does not control **Smooth Path**.

[Revisit the edit](fixpoint.md) · [How smoothing works](spline.md)
