# 42.3   Check the reconstruction after editing

Display the Tortuous route with [Straightened CPR](straightview.md) and an [orthogonal section](sectionsv.md). Use an 18 mm section near 15 mm along the route. Record the path length and position before and after Smooth Path.

![Figure 169. Straightened strips before and after smoothing with the same 22 mm field. The line remains central by construction.](../assets/manual/v-bendstrip.png)

![Figure 170. Orthogonal samples at the same numerical distance. A change of tangent can alter the cut even when the control points stay put.](../assets/manual/v-bendplane.png)

Counting reconstructed samples at or above 170 and multiplying by 0.25 mm² gave 28.25 and 28.00 mm² in this example. This is a separate calculation on image samples. The ideal area is 28.27 mm².

The new curve changes cumulative distance, frames, CPR, sections and the profile. Existing measurement coordinates stay tied to their acquisition geometry. Inspect **Needs review** and repeat the measurement on the current plane if needed.

[Review saved measurements](recallv.md)
