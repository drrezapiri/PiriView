# 67.5   Fill a hole or smooth an edge

**Exercise 17d.** From the original run **Fill holes** alone with Max. hole 0, then **Gaussian smooth** alone with Sigma 2 mm. Use True 3D and separate packages.

![Figure 235. Zero selects All holes. Sigma is a length in the second package.](../assets/manual/l-gapset.png)

![Figure 236. Original, filled, smoothed. The bright centre of the larger low ring was a real high observation.](../assets/manual/l-gap.png)

Fill holes finds face-connected background regions that cannot reach the boundary. A positive maximum admits sizes up to and including it. Zero removes the upper restriction. The limit runs to 1,000,000,000 mm³ or mm². Here 71 positions move to defect, a gain of 0.142 mL. A planar ring can enclose a gap that is open in 3D.

Gaussian smooth filters binary membership with a separable Gaussian, using outside background and a kernel extending about three standard deviations. Membership at or above 0.5 survives. Sigma can be 0.01–100 mm. Here it corresponds to two columns, two rows and one slice. The result can grow or shrink. This run loses 447 voxels.

Both methods preserve valid coverage through the final clip. Check the original numerical values before calling a filled area an error correction. Reduce the limit or sigma if important structure is lost.

[Hole size](cavities.md) · [Smoothing](smoothmask.md) · [Counts](opcounts.md)
