# 31.6   Choose a heatmap resolution

**3D exercise 19 · Look for lost gaps.** Use Stage/Gradient and Shells labels 2–5 in Volume, Linear ramp, 35%, Rainbow 0–120. Keep the camera still.

1. Select **Heatmap resolution → Original resolution**. Read the texture dimensions and spacing under the control. This selection produced 80 × 49 × 80 including padding at 1 mm.
2. Compare **Balanced resolution**, then **Low resolution**. Look at bead outlines and the fork. Return to Original to check fine boundaries or **Automatic** if memory is tight.

![Figure 134. Low with the same camera as the original grid in section 31.4. A small isolated sample can remain visible yet occupy an exaggerated block.](../assets/manual/z-texture.png)

| Setting | Starting grid |
|---|---|
| Automatic | Finest integer factor that fits the estimates. |
| Original resolution | Factor 1 on the segmentation grid. Can be rejected if too large. |
| Balanced resolution | Starts at factor 2 per axis, about one eighth the dense storage. |
| Low resolution | Starts at factor 4, about one sixty-fourth before padding. |

The last two can reduce further to fit. Each block keeps its **maximum finite selected sample**. Lower neighbours can disappear. Thin targets can thicken or join. Unsupported blocks and padding stay clear. This reduction is independent of ray step, screen size and video dimensions.

If a change fails, check the last applied setting and [memory message](capacity.md). Use the original arrays for [numerical comparisons](unchanged.md).
