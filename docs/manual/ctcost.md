# 40.2   Tune the image search

Select a regular Ax, Cor or Sag image with Slab Off. The image tracker looks for a continuous bright route between successive constraints. It combines source intensities with Gaussian filtering at 0.7 and 1.7 mm. A physical shortest-path search (A*) balances travel distance, intensity agreement and support away from boundaries. Up to 26 neighbours are considered. Diagonal moves also need support through intervening neighbours.

![Figure 161. Expand Advanced Tracking Settings before generating. Each multiplier starts at 1.00 and steps by 0.20. Changes require a fresh proposal.](../assets/manual/v-settings.png)

| Unitless setting | Increase | Decrease |
| --- | --- | --- |
| Search-region expansion, 1–3 | Admit detours and more competing branches. Larger regions cost more. | Focus on the anchor span. A wide bend can be cut off. |
| Intensity tolerance, 0.6–1.6 | Admit more variation through a dim segment. A nearby structure may also qualify. | Prefer similar values. A narrow or uneven segment may drop out. |
| Structural preference, 0–2 | Favour broad, supported interiors. A wider branch can win. | Reduce that penalty, down to zero. Edge shortcuts become easier. |

The initial margin is 18% of the physical bounding-box diagonal of the constraints, clipped to 12–35 mm before expansion. In the native search the base tolerance is 30% of estimated enhancement, limited to 30–110 source units before scaling. The window does not change these inputs.

[Inspect limits](budget.md) · [Retry a route](extendpath.md)
