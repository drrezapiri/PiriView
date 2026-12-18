# 109.1   Start from the three saved cases

Return to the **Block study** project. Open **File → Batch Workspace…**. Save any open case and confirm the three reference masks in the [case tree](blocktree.md). Keep the original files in place. A published Dataset is unnecessary for this calculation.

1. Clear earlier checks. Check **Case A**, **Case B** and **Case C**. Use **Statistics… → Statistics…**. Verify the count at the top. Highlighting one row alone is insufficient.
2. On **Calculation** choose **Quantitative statistics**. Leave **image** checked. Scroll inside this upper pane to reach the settings and Run button. The lower pane shows stored jobs.
3. For this first run use Block in the Ref segmentation of each case. Leave Marker and all Test rows clear. Finish the [selection](blockregions.md) before running.

![Figure 366. Three saved cases with one source role. Export applies to a historical job.](../assets/manual/b-quant.png)

To evaluate two masks against each other, switch to [Segmentation comparison](blockpair.md). That calculation uses pairs of label maps and has its own controls and export.

[Verify an imported copy and preserve results](blockmove.md) · [Select the intended region in each case](blockregions.md)
