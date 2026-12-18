# 25.8   Interpret PET uptake and peak

Use a calibrated PET component. Keep original activity and derived SUVbw columns separate. The following are arithmetic examples. They do not declare a calibration for the tutorial images.

**SUVbw mean** averages finite calibrated values. **SUVbw maximum** takes the largest. With 1, 2, 3 and 4 SUVbw these give 2.5 and 4. A missing or invalid calibration precludes these results. Neither changes when the uptake-volume rule changes.

## Selection and products

Under **PET uptake-volume selection**, choose **Entire segmentation**, **SUV at least…** (inclusive, initially 2.5) or **At least X% of the segmentation’s SUVmax**. At 75% of 4 the cutoff is 3. For the four values above and 2 mm³ voxels, two qualify.

| Measure | Calculation | Example |
|---|---|---|
| PET selected uptake volume | Qualified count × voxel volume in mL | 2 × 0.002 = 0.004 mL |
| PET uptake × volume | Sum of selected SUVbw × one voxel’s mL | 7 × 0.002 = 0.014 SUVbw × mL |
| FDG metabolic volume | Same volume with FDG confirmed | 0.004 mL |
| FDG total lesion glycolysis | Same product with FDG confirmed | 0.014 SUVbw × mL |

These volume measures require eligible volumetric scope with complete finite samples. For unknown or other tracer use the general PET names. Do not infer glycolysis.

## SUVbw peak (1 mL)

For a whole volume, centre a physical 1 mL sphere (radius about 6.20 mm) at each region lattice centre. Sample linearly using fixed 1 mm midpoint integration. Take the largest complete sphere mean. Uniform SUVbw 3 with full support gives 3. The sphere may sample outside the label. Incomplete source support, invalid samples or resource limits can prevent a result. This is a research method.

[Calibration](calibrated.md) · [Source sampling](statinputs.md)
