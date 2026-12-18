# 24.1   Measure one label

**Exercise 14 · Compare volume with area.** Use [Field and Truth](lab.md), axial 17. Select Ramp in Segmentation. Open **Statistics** with the bar-chart icon. Check the actual selection even if a label was already highlighted.

1. Expand **Source** and choose Field. Under **Region** choose **Segment(s)**, open the checklist and check only Ramp. Choose **Whole volume**.
2. Expand **Metrics** and **More**. Include Region positions, Volume, Mean and Population SD. Choose **Run**. Wait for Done, then use **Open results**. Expect 400 positions, 800 mm³, mean 45 and SD about 28.72.
3. Return to the palette. Choose **Captured slice** and press **Capture slice** (then **Recapture** to update) with Field on axial 17. Check the plane summary. Include **Area**, then Run again. Expect 80 positions and 80 mm², with the same mean.

![Figure 100. Two runs on the same label. The scope and available metrics change when a plane is captured.](../assets/manual/rampinputs.png)

If Run is unavailable check the message at the bottom, selected source, checked regions, usable metrics and any missing range inputs. If the area is zero, return to image 17 and capture again. Scrolling after capture leaves the recorded plane fixed. Changing source clears it.

[How samples are chosen](statinputs.md) · [Check the numbers](counts.md) · [Open results](resultswindow.md)
