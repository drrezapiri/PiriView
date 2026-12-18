# 25.10   Compare boundaries and summarize cases

Continue the [shifted Ramp example](agreement.md). Place the centres of all exposed faces, including cavity faces, in a shared physical frame. For every centre find the nearest centre on the other surface. Repeat in reverse. Use each mask’s native faces. A missing surface or an exceeded search limit can leave these results unavailable.

| Metric | Definition | Two-column shift |
|---|---|---|
| Hausdorff distance (HD100) | Largest distance in either direction | 2 mm |
| HD95 (pooled surface points) | Type-7 P95 of both lists together, equal weight per point | 2 mm |
| Surface Dice (voxel faces) | Area of faces passing the distance tolerance on both sides divided by total area of both surfaces | 0.55385 at 0 mm, 1 at 2 mm |

Each block has 340 exposed faces and 520 mm² of surface. The two directions contribute 680 distances. At zero tolerance coincident face centres account for 288 mm² per block. The fraction is 576 / 1,040. A larger tolerance accepts more disagreement. Record the chosen value.

## How to read cohort rows

Macro summaries use one eligible result per case per group. Check eligible count and exclusions. For Dice values 0.8 and 1, count = 2, minimum = 0.8, maximum = 1, mean and median = 0.9. Cohort **SD** divides the sum of squared deviations by n − 1 before taking the square root. Here it is 0.14142. One case has no sample SD. This differs from [voxel Population SD](moments.md).

Micro overlap pools TP, FP and FN before computing ratios. Add a perfect second case with 100 positives to this example. Pooled Dice is 840 / 1,000 = 0.84. Distances and Surface Dice cannot be reconstructed from pooled voxel counts.

[Choose pairs](batchmetrics.md) · [Check the practice data](verifylab.md) · [Repeat at five tolerances](study9203.md)
