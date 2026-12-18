# 116.2   Read HD100 and HD95 and check ASD availability

In Per-case comparison scroll right. Use the same row order as the [overlap table](blockoverlap.md). A and C both have a 2 mm maximum discrepancy. B and the Marker rows coincide.

![Figure 391. Boundary results and effective tolerance for the same six rows.](../assets/manual/b-distances.png)

**HD100** is the largest nearest-centre distance across both directions. An isolated distant island can dominate it.

**HD95** pools both directed lists and takes their linear 95th percentile. Sort the N distances, count from zero and locate (N − 1) × 0.95. For A, 607 × 0.95 = 576.65. Weight entries 576 and 577 by 0.35 and 0.65. Both are 2 mm. This construction differs from taking the maximum of two directed percentiles.

**Average surface distance (ASD)** would require averaging distances under a specified directional and weighting convention. This version offers no ASD or ASSD output. Neither a percentile nor the maximum determines that mean. Do not relabel an exported HD95 as ASD.

[Count physical surface samples](blockfaces.md) · [Explain a perfect Surface Dice with imperfect overlap](blocksurface.md)
