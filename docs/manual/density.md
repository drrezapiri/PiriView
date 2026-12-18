# 29.3   Balance opacity and detail

**Continue 3D exercise 8.** Use the [Chest setup](tissue.md), Soft tissue and Anterior. Keep the camera and quality unchanged.

1. Set **CT opacity** to 0%, then 5%, then 100%. At zero, the direction cube can remain visible even though there is no visible anatomy. At high opacity many faint samples in front can hide the dense bar behind them.

![Figure 122. Zero, low and full CT opacity. Look for the bar through the centre of the middle rendering.](../assets/manual/z-density.png)

2. Restore 35%. At intensity 80, the Soft tissue opacity knot is 0.18. At 35% its scaled value is 0.063. The final pixel depends on many samples, shading and depth.
3. Compare **CT quality → Interactive** and **High** after letting each redraw finish. For subtle differences enlarge the figure. The repeating texture was built into the simulated image.

![Figure 123. Interactive and High. Smaller ray steps change fine detail. They do not remove the synthetic intensity variation.](../assets/manual/z-rays.png)

Ordinary CT composite uses linear interpolation and fixed shading. Missing coverage in a masked image requires special sampling. There is no light direction, denoising or background colour control. For a noisy volume, inspect the original slices, try a less sensitive preset and reduce opacity. If High is too slow, restore Balanced.

[Quality and memory](quality3d.md) · [Masked data](missing3d.md)
