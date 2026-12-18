# 67.2   Shrink or expand the defect

**Exercise 17a.** Start each run on Lung perfusion at 20. Add **Erode** alone to one package and **Dilate** alone to another. Set Radius 2.00 mm and True 3D for both. Save and apply separately.

![Figure 229. The two active rows use the same physical radius.](../assets/manual/l-sizeset.png)

![Figure 230. Original, Erode, Dilate. Compare the inner hole and the fringe of the larger low region.](../assets/manual/l-size.png)

Erode keeps centres farther than the radius from background. Dilate adds centres within the radius of foreground. The working grid is padded with background. Distances are Euclidean in physical space with a small numerical tolerance. In 2D the ball becomes an in-plane disk. Outside the eligible region additions are discarded.

The radius field covers 0.01–100 mm. At 2 mm, a direct neighbour two columns away qualifies, as does a neighbour one slice away. A diagonal combining both does not. A radius smaller than every grid step can appear to do nothing.

From 7.130 mL, erosion leaves **2.608 mL** and dilation reaches **12.370 mL**. Normal changes in the opposite direction. If both results grow, review Tool and source identity, then retry from the original.

[Boundary operations](sizechange.md) · [Opening and closing](lungshape.md)
