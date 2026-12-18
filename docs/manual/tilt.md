# 11.5   Refine the stack and linked views

![Figure 38. Left, the applied oblique section. Right, the planner controls. Changing Scroll step changes how far one wheel step travels.](../assets/manual/tilted.png)

## Control the reconstruction

Angles rotate the source planes about patient X, then Y, then Z around the shared point. The fields span −180° to +180° with half-degree steps. **Reset orientation** zeroes the angles. Reposition the point separately. The applied plane is editable by reopening **Oblique MPR…**.

**Scroll step** sets the separation of adjacent sections from 0.01 to 1,000 mm. The initial step normally follows the smallest source spacing. Smaller steps increase the number of views without improving source resolution. Slab sampling uses the smallest source spacing independently of this step.

The preview can use a reduced grid up to 384 samples per dimension. The applied plane uses a finer grid where needed, bounded to 2,048 samples per dimension. In-plane sampling can therefore be coarser over a wide field. Check the applied view at the intended scale.

## Transfer the angle

Assign the source to the destination first. Enable **Sync scrolling**, include only the visible compatible peers and select **Also apply orientation to visible synced views**. Each peer needs a valid coordinate relationship. A fusion comparison alone may be insufficient. If a peer is rejected, exclude it or apply only to the destination.

[Check display and measurements](planeuse.md) · [Review links](linking.md)
