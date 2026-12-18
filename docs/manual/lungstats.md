# 68.1   Measure both classes independently

**Lung exercise 14 · Reconcile Statistics and Quick.** Start at [exercise 13](lungquick.md). Select the original result. Click the masked overlay cell, then open the bar-chart **Statistics** palette.

1. Under **Source** choose the masked overlay for Study Signal. Under **Region → Segment(s)** check only Perfusion defect under the original. Select **Whole volume**.
2. Under **Metrics** and **More** include Region positions, Volume, Mean and Population SD. Click **Run**, wait, then **Open results**. Repeat with Normal perfusion alone.

![Figure 242. Left, the numerical map. Right, the alternative CT source used for the control experiment. These captures use the equivalent Study Stats run.](../assets/manual/l-metrics.png)

3. Expect 7,130 and 153,014 mm³. Divide 7,130 by their sum and multiply by 100. This agrees with 4.452243%, displayed as 4.5%. If you see area, restore Whole volume. If labels repeat, check the parent.

[Read both rows](lungrows.md) · [Metric inputs](statinputs.md)
