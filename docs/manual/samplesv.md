# 43.2   Separate path sampling from image detail

The path is a series of physical chords. Accumulate their lengths from P1. For a point between stations, locate the corresponding chord first. A cross-section through this point can fall between the acquired slices.

The final working frame grid uses the smallest source spacing as a target. Divide the length by that spacing, round up and use at most 767 intervals with both endpoints. A 96 mm line on the 0.5 mm grid gives 193 stations. A longer line can therefore have a coarser step.

![Figure 172. Oblique viewed as a source slice and as a perpendicular section. The smooth display between samples adds no new acquired detail.](../assets/manual/v-grid.png)

**Field of view (FOV)** is the physical width requested around the path. On the regular cross-grid the interval count is even, from 2 to 256. At 18 mm and 0.5 mm spacing there are 36 intervals and 37 samples across. Stretched and Projected sheets also bound the displayed grid to 768 rows and 384 columns.

Image values between centres use trilinear interpolation from neighbouring voxels. Outside the source a value can be undefined. Label identity is categorical. The diameter graph instead intersects the native labelled cells with a physical plane.

During a rapid change a preview can be coarser. Let it settle before placing a measurement. Magnification enlarges the display without changing these physical limits.

[Compare frames](comparecpr.md) · [Read the graph](diamgraph.md)
