# 54.1   Investigate tortuosity

**Exercise 20 · Quantify what straightening hides.** Open Tortuous.nii.gz, with TortuousMask.nii.gz as its segmentation. Use Cor 65, Slab Off and the 17-point manual procedure in [Exercise 8](bends.md).

1. Follow two complete waves. Start and end at L = 0, with S from −48 to +48 mm. The peaks reach L = ±11. Record the length before and after **Smooth Path**.
2. Turn on Lumen and inspect each outer turn. Display a Straightened and a Stretched view in adjacent cells. Move an orthogonal section over the same turning point.
3. Calculate the ratio of route length to endpoint separation outside the application. Compare with the continuous reference below.

![Figure 200. The 17-point manual path and the two-wave source. Small directional errors at the crests affect the next section.](../assets/manual/v-wave.png)

For this model L = 11 sin(π(S + 48) / 24). Integrating √(1 + (dL/dS)²) from −48 to +48 gives 134.632 mm. Endpoint separation is 96 mm. This definition of tortuosity gives 1.4024, dimensionless. The 134.292 mm interpolated route gives 1.3989. Both ratios are educational calculations.

If the length is implausibly short, inspect every crest for skipped anchors. If longer than expected, inspect drawing order and jitter. A straight strip can conceal both problems.

[Reference coordinates](arteries.md) · [Review effects](bendcheck.md)
