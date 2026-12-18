# 92.5   Verify the surface calculation independently

The supplied batch_case.py computes an independent result from Boolean arrays. For each file axis it pads with background and takes successive differences. Nonzero transitions locate exposed faces at half-integer coordinates. It scales positions by spacing and weights each face by voxel volume divided by spacing along its normal. These examples have aligned orthogonal grids and a shared origin per pair.

Two SciPy cKDTree queries give opposite-direction nearest distances. NumPy calculates the pooled 95th percentile. Thresholding the distance vector and summing the associated areas gives the score at each tolerance.

**Independent check at zero.** A Case_004 cube has 600 unit-area faces. Four sides each share 8 × 10 face centres. Both directions therefore give 640 / 1,200 = 0.533333. The end faces do not coincide. In Case_005 spacing is 2 × 1 × 2 mm. The same count pattern has different area weights.

**Limits.** Resource checks include combined surface points up to two million, 64 million distance pairs and four million node visits, with additional working-memory limits. Inspect Status and Reason. A small isolated region can affect HD100 even when it contributes little area. Specify the metric implementation and tolerance when comparing with other software.

[Face method](study9202.md) · [Rebuild the arrays](study9706.md)
