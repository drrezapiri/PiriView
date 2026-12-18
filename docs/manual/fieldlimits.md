# 45.3   Predict the available width

Let h be the smallest spacing and D the shortest grid dimension in physical units, using sample count times spacing. The ordinary upper bound is the smaller of D and 160 mm, with a floor of h. The lower bound is the larger of 1 mm and 4h, limited by the upper bound. Automatic uses 15% of D within those ordinary limits.

For Straight, D = 64.5 mm, giving 2–64.5 mm and Automatic = 9.675 mm. These ordinary limits apply to Straightened, Projected and orthogonal FOV. **Stretched** instead uses a path- and angle-dependent manual upper bound.

![Figure 178. Long at 42°. A symmetric field wider than 160 mm is possible on this diagonal through the source.](../assets/manual/v-wide.png)

PiriView intersects parallel lines through the path with the physical source box and uses twice the farthest supported offset. One side may run outside the box well before the other. The algorithm checks represented vertices and 768 distributed stations for a current path.

Try Long.nii.gz at Cor 73 with a path from Ax 11 to 391. Set **Stretched**, choose 42° and increase FOV to its limit. Check the effective width after rotating. A field exceeding 160 mm still obeys the bounded grid. Coarser sampling can hide a small feature. Reduce FOV for a closer check.

[Long-vessel constraints](budget.md) · [Frame sampling](samplesv.md)
