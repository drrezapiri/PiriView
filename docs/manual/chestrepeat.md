# 71.1   Recover the forty transferred positions

Switch to the **Stage** folder. Follow [3D exercise 20](paired.md) with Chest, Flow and Pair. Keep the reviewed transform, select Pair and leave cropping **on**. This case has 1 mm³ voxels. Its overlay range inside the mask is 10–89.

1. Generate at 20. Record the two counts from Statistics. Run [3D exercise 21](postscene.md) with **Remove small islands** alone, True 3D, Min. island 60 mm³. This is a different recipe from Study clean.
2. Select each result and expand Quick Perfusion Defect. Compare full precision from the counts.

![Figure 251. Both results display 8.9%. The difference becomes visible in the class counts.](../assets/manual/l-stage.png)

| Measure | Original | After removal |
|---|---|---|
| Defect | 19,762 | 19,722 |
| Normal | 201,740 | 201,780 |
| Classified | 221,502 | 221,502 |
| PD% | 8.921816 | 8.903757 |

3. Subtract the original from the processed fraction. The difference is −0.018059 percentage points. Relative change is 100 × (19,722 − 19,762) / 19,762 = −0.202409% because the denominators are equal.

Independent six-neighbour labelling finds four components. Islands of 33 and 7 fall below 60. All 40 positions become normal. If counts differ, verify you used Stage, cropping on and only one removal step.

[Compare the surfaces](stageagain.md) · [Earlier check](postcheck.md)
