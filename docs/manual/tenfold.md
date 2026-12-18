# 70.3   Preserve the comparison after scaling

**Lung exercise 21 · Test the numerical rule.** Use the Pulmonary files. Here the factor of ten comes from the file itself.

1. Confirm the original Study Signal reference at 20. In a separate case replace Signal with **Tenfold**. Keep Thoracic, Sides, original alignment, both labels and cropping off.
2. Compare the two measured ranges. Set Cutoff to **200** on Tenfold and choose **Segmentation generation**. For a similar separate scalar display use WL 300 and WW 800 in place of 30 and 80.

![Figure 249. Signal spans −5 to 58. Tenfold spans −50 to 580. Both show the corresponding entered cutoff.](../assets/manual/l-factor.png)

![Figure 250. The two independent classifications at 20 and 200 agree at every position.](../assets/manual/l-equivalent.png)

3. Check 3,565 low, 76,507 high and 4.4522% in each case. The reason is x ≤ 20 exactly when 10x ≤ 200 for these samples. Keeping 20 on Tenfold instead tests original x ≤ 2.

If results differ, inspect the numeric field, validity and source identity. Changing a colormap cannot compensate. An offset, nonlinear transform or different acquisition requires separate evaluation.

[Exact equality](ties.md) · [DICOM rescaling](lungscale.md)
