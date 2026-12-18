# 31.5   Shape the opacity curve

**3D exercise 18 · Emphasize high values without editing the image.** Start with [Volume](voxelheat.md), Gradient 0–120, Original resolution and opacity 35%.

1. Choose **Linear ramp** to start with endpoints 0% and 100%. Change to **Custom**. Choose **Add**. It inserts a midpoint in the widest gap.
2. Select the middle node. Set **Point value** to 60 and **Point opacity** to 5%. At 60 the multiplier is now 0.05 × 0.35 = 0.0175. Compare the pale low-value region with the high-value Oval.

![Figure 133. The middle point sits just above the baseline. The result retains a bright Oval while suppressing the lower end of the field.](../assets/manual/z-curve.png)

3. Click free graph space to insert or left-drag a node. Use **Remove** or right-click an internal point to delete it. Endpoints remain at the range limits. Their heights can change. Up to 12 nodes fit, with increasing positions.
4. Try [Surface + Volume](voxelheat.md) with 25% surface opacity. Restore Linear ramp if the result vanishes.

Heights interpolate between points. Positions are stored as fractions of the span, so a change of limits changes the source value represented by each node. Choosing Linear ramp or Uniform replaces the points. Record a custom curve before switching.

[Reduced grids](texture.md) · [Record settings](png.md)
