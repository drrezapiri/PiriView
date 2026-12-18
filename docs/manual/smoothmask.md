# 21.4   Smooth a jagged edge

On [original Repair](processing.md) choose **Gaussian smooth → True 3D**. Set **Sigma** to 2 mm. Apply once and inspect the notch and narrow spur.

![Figure 88. A 2 mm Gaussian smooth changes 630 positions. The net loss is only 322 voxels.](../assets/manual/smoothing.png)

## Why the two numbers differ

The mask is treated as 1 inside and 0 outside. Neighbouring values contribute with weights proportional to exp(−distance² / (2 × sigma²)). The sampled kernel is normalized along each axis and extends about three standard deviations. External samples count as background. A result of **0.5 or greater** is inside.

**Sigma** uses the radius control’s 1 mm initial value and 0.01–100 mm range. At 2 mm the spread covers two axial pixel steps per standard deviation but only one slice step. The image intensities play no part. An extremely wide kernel may exceed the processing limit.

For Repair, 476 positions leave and 154 enter. The result is **7,388 voxels / 14.776 mL**. Check by adding 154 to 7,710 and subtracting 476. Larger sigma suppresses more fine variation and can extinguish small islands, close gaps or remove a narrow branch. Volume is not conserved. Decrease sigma to retain detail.

Undo before the next comparison. If a boundary must follow an image edge, use [guided contours](keys.md) or inspect a manual correction against the source.

[Measure the effect](comparevol.md) · [Fill an enclosed hole](cavities.md)
