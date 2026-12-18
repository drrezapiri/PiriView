# 19.2   Understand the adaptive interval

Use [Field without Truth](lab.md). In Adaptive from seed, **Diameter** specifies the physical sampling sphere around the mapped seed. It does not set the maximum tumour or object diameter. A 6 mm diameter reaches 3 mm in each direction. With 2 mm between slices this includes centres on the adjacent planes but none two slices away.

## Reproduce the estimate

1. Use 6 mm at Row 69, Col 78 on axial image 17. Take finite source voxel centres inside the sphere. The 71 values come from the numerical image before colour and windowing.
2. Find the median m and the median absolute deviation D = median of |x − m|. Compute a spread s as the largest of 1, 1.4826 × D and (P90 − P10) / 2.563.
3. Use **m − 3s to m + 3s**. Here m = 200 and D = 2. The displayed limits round to **191.1–208.9**. The left edge includes brighter material, some above the upper limit.

![Figure 76. One seed, its zero-based array coordinates in the list and the estimated interval. The image status uses one-based row and column.](../assets/manual/estimate.png)

## When to move or resize

A small sample may miss variation. A large one may include the neighbour or background. Fewer than five samples, a clipped border or s above the larger of 10 and half |m| warrants review. An empty finite sample fails. A bounding box over two million positions requires a smaller brush.

Select a seed and edit its endpoints to override the estimate. **Re-estimate all seed ranges** discards corrections and resamples. A unit label alone cannot calibrate Field.

[Shape calculation](compact.md) · [Compare the four results](fourways.md)
