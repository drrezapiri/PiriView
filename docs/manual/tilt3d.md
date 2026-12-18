# 30.3   Angle a section through the scene

**3D exercise 13 · Pass a sloping plane through Shells.** Begin with the [label face](faces.md) through axial 51, both switches on and all five labels selected.

1. Tick **Oblique cutaway**. Enter **Tilt horizontal** 34°, **Tilt vertical** 15° and **Normal offset** 3 mm. Look from below. Compare which parts of Pearl and Oval intersect the plane.
2. Enable **Show plane handles in 3D**. Drag the normal to rotate or the origin to reposition. Watch the numbers, release and wait for the detailed redraw. Hide handles before capture.

![Figure 128. The numeric settings and the angled cut. If only blue is visible, rotate toward the opening or flip the kept side.](../assets/manual/z-tilt.png)

The plane starts at the centre of its base slice. The first turn is about the horizontal axis (−180° to 180°), the second about the tilted vertical (−90° to 90°). Offset travels along the resulting normal in millimetres. Although the field allows ±1,000,000 mm, even a small fraction can leave the data.

A handle move can enable oblique mode. Handles need a face or active clip. **Reset tilt / offset** zeros all three fields. Changing Base plane also zeros them. Clear Oblique cutaway to use a native section. Labels use discrete sampling and the image uses scalar interpolation.

[Centre on this plane](pivot.md) · [Crop by native axis](boxcrop.md)
