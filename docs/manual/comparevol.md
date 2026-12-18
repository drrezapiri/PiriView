# 24.6   Compare original and processed volumes

**Exercise 15 · Test the effect of filling a void.** Begin with unchanged [Truth on Field](lab.md). The image stays fixed. Only the membership of Repair changes.

1. In Statistics choose **Field → Segment(s) → Repair → Whole volume**. Select **Region positions**, **Volume**, **Mean** and **Population SD**. Run. Open results and export the original run.

![Figure 105. Original Repair has 7,710 voxels at intensity 150. Its volume is 15,420 mm³.](../assets/manual/oldvolume.png)

2. Close the window without deleting the tab. Apply the [two-step sequence](clean.md) with 60 mm³ then All holes. Reselect Repair and repeat the same calculation. Check the newer tab’s time.

![Figure 106. After the two edits the count is 7,790 and the volume is 15,580 mm³. Both runs remain accessible here.](../assets/manual/newvolume.png)

3. Report the signed difference as 160 mm³ or 0.160 mL. Relative to the original, 100 × 160 / 15,420 = **1.04%**. This percentage is a separate calculation.

## Why did the mean fall?

The surviving 7,682 original samples are 150. The 108 former cavity positions still hold −500. The new mean is (7,682 × 150 − 108 × 500) / 7,790 = **140.98845**, with population SD about 76.00. Filling changed the region, leaving the image unchanged.

If both rows show the same old values, check the label, scope and freshness, then run again. Reopen the clean project if an extra edit slipped in.

[Check arithmetic](moments.md) · [Save the complete case](returnlab.md)
