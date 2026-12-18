# 117.1   Give each eligible case equal weight

Select **Cohort summary**. Find group Block, metric dice, aggregation **Case-average / macro**. Read Eligible cases before Mean. The exercise should show three.

![Figure 392. Block Dice and IoU have separate rows. The sample SD describes variation across cases.](../assets/manual/b-macro.png)

For Block the Dice values are 0.8, 1 and 2/3. Their mean is (0.8 + 1 + 2/3) / 3 ≈ 0.822222. The median is 0.8, minimum 2/3 and maximum 1.

Calculate the sample SD by subtracting the mean from each eligible value, squaring each difference and adding them. Divide by n − 1, then take the square root. Here the squared deviations sum to about 0.0562963. Dividing by 2 and taking the root gives 0.167774. One eligible case cannot supply a sample SD.

This gives small C the same influence as large A. It also gives each case its own vote when several cases belong to one patient. A patient/group identifier does not combine repeated examinations into one observation.

[Investigate unavailable boundary measurements](blocklimits.md) · [Pool voxel counts before dividing](blockmicro.md)
