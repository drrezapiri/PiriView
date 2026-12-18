# 86.1   Save and reuse a calculation preset

**Batch exercise 11 · Freeze measurement settings.** Start with Signal study, all cases checked and the [Reference Core selection](study8502.md) resolved for each. Use role image and **Whole volume**.

1. Open **Metrics and CT/PET options…**. Clear **Use source-specific metric defaults**. Clear unwanted groups and choose Region positions, Volume, Mean, Minimum and Maximum. Set **Recorded histogram bins** to 64 and accept.

2. Choose **Save calculation preset…** and name the file Signal.json. Record the role order. Run the study once.

3. Choose **Open calculation preset…** and load Signal.json. Verify every map, label and role. **Run selected cases** again. Export a separate copy.

![Figure 296. Scroll to the bottom of Calculation. The buttons for a reusable calculation sit above the run controls.](../assets/manual/c-296.png)

**Check.** The two tutorial exports agreed on all 60 measurement rows including missing values. Run identities and timestamps can differ. If roles are absent, return to a compatible cohort. If you changed the preset file, recover the original or inspect the recorded plan.

[Which settings travel](study8602.md) · [Check values](study8603.md)
