# 115.1   Understand which voxels are compared

For one mapped pair, PiriView treats the chosen integer on each side as foreground. Other labels count as background for that pair. The calculation traverses the reference mask grid.

![Figure 388. Case A in the viewer. The narrow strips on opposite sides of Block show excess and missed foreground.](../assets/manual/b-viewer.png)

## Same or transformed grid

- When the grids and validated relationship allow exact correspondence, the two integer arrays are read at matching positions.
- Otherwise each reference voxel centre is mapped into comparison coordinates using the inverse of the validated comparison-to-reference transform. The nearest comparison label is selected. Integer labels are never blended.
- On one axis with N positions, support extends from −0.5 inclusive to N − 0.5 exclusive. Inside it, take the floor of index + 0.5. Outside support the comparison contributes background.

If the comparison has a smaller field of view, a reference positive beyond that view can become a false negative. Comparison positives beyond the reference lattice are outside the overlap count. Reversing the inputs can therefore affect more than precision and recall.

> A shared shape alone cannot authorize sampling. If the reason is **spatial_relationship_not_validated**, inspect the [saved associations](blockqc.md) and physical frames. Surface calculations use the [native boundaries](blockfaces.md) in a common frame.

[Select the outputs and start the comparison](blockreport.md) · [Calculate Dice and Jaccard by hand](blockoverlap.md)
