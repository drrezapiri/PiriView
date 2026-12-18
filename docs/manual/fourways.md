# 19.4   Compare the four modes fairly

**Exercise 7 · Vary one choice at a time.** Use Field alone with empty Isolate. Target is the lower left lobe of the touching pair. The reference contains 2,047 Target voxels and 1,053 Neighbour voxels. Keep Truth separate during growth.

1. On axial image 17 set **Whole volume**, **Add**, 6 faces, one contact, 100 mL and preview on. Set **Diameter** to 6 mm and **Shape strength** to 1 where shown. For Manual use 195–214. For Adaptive leave the estimate unchanged.
2. Set each combination below. Activate **Pick seed** and click exactly **Row 69, Col 78**. Inspect the outer edge, bridge and second lobe. Record the preview. Accept, check the label and undo to empty before the next row.

![Figure 77. Manual with Free on the left reaches the neighbour. Compact on the right loses part of the target margin.](../assets/manual/manualgrowth.png)

![Figure 78. Adaptive with Free on the left and Compact on the right. Inspect the bright textured edge.](../assets/manual/autogrowth.png)

| Threshold and growth | Added voxels | Volume and observation |
|---|---|---|
| Manual + Free | 3,100 | 6.200 mL · both lobes |
| Manual + Compact | 1,845 | 3.690 mL · restricted rim |
| Adaptive + Free | 2,931 | 5.862 mL · leakage persists |
| Adaptive + Compact | 1,680 | 3.360 mL · missing texture |

If the counts differ, reset the label, contacts and seed position. Agreement in count cannot establish spatial agreement. [Correct leakage](leak.md) · [Check the interval](estimate.md)
