# 112.3   Define the uptake-volume rule

Use an eligible calibrated PET source. Select **Show PET uptake options**. Choose one rule under **PET uptake-volume selection**.

![Figure 378. A relative threshold is recalculated from each segmentation’s own SUVmax.](../assets/manual/b-uptake.png)

- **Entire segmentation** uses the full eligible region.
- **SUV at least…** uses an inclusive fixed threshold from 0 to 1,000,000. For example, 2.5 admits 2.5.
- **At least X% of the segmentation’s SUVmax** accepts 0.001–100%. With SUVmax 8 and 40%, the cutoff is 3.2.

Select the required PET metrics separately. This rule affects uptake volume and its product with uptake. The overall SUVbw mean, maximum and 1 mL peak retain their own definitions.

For selected SUVbw values 3 and 4 and 2 mm³ voxels, selected volume = 0.004 mL and product = (3 + 4) × 0.002 = 0.014 SUVbw × mL. FDG metabolic volume and total lesion glycolysis require the corresponding tracer evidence. See [PET peak and eligibility](uptake.md).

[Use an inclusive HU range on an eligible source](blockct.md) · [Distinguish three numerical selections](blockrangecheck.md)
