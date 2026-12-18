# 88.2   Determine whether SUV is available

**Show PET uptake options** exposes an uptake selection rule. First confirm that a suitable calibration was saved for each original. A CT/PET fusion does not itself supply one.

For static corrected activity in Bq/mL verify weight, administered dose, tracer, half-life, decay reference and elapsed time where required. For already verified SUVbw use the corresponding declaration. Unknown counts and missing or inconsistent metadata cannot establish SUVbw. Preserve original units and record unavailable measures. See [the full calculation](calibrated.md).

**Simulated metadata.** At ADMIN, 10,000 Bq/mL × 70,000 g / 350,000,000 Bq gives 2 SUVbw. This arithmetic does not validate any tutorial image.

| PET uptake-volume selection | Effect |
|---|---|
| Entire segmentation | Use eligible values across the region. |
| SUV at least… | Inclusive threshold, initially 2.5. Range 0 to 1,000,000. |
| At least X% of the segmentation’s SUVmax | Enter 0.001 to 100%. For 1, 2, 3, 4 at 75%, select 3 and 4. |

At 2 mm³ per voxel the last example yields 0.004 mL and 0.014 SUVbw × mL. Mean and maximum of the original region stay 2.5 and 4. Check the distinct conformance and volume requirements for peak and FDG metrics.

[PET definitions](uptake.md) · [Source filters](study8803.md)
