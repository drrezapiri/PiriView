# 25.6   Filter intensities inside a label

Use Ramp with **Whole volume**. Add the Filtered metrics under **More**. Open **Details / Debug…**, enable the source’s **optional range** and choose original source units. Enter inclusive limits **20** and **50**. Close details and Run. If prompted to set a source range, check the selected component. SUVbw requires an eligible calibration.

![Figure 108. The project preset controls and an inclusive filter. Unfiltered values remain available.](../assets/manual/rangedetail.png)

| Displayed measure | Calculation | Result |
|---|---|---|
| Filtered samples | K, finite values between both limits | 4 × 40 = 160 |
| Filtered fraction | K / F | 0.40, or 40% |
| Filtered minimum and Filtered maximum | Smallest and largest retained intensity | 20 and 50 |
| Filtered mean | Retained sum / K | 5,600 / 160 = 35 |
| Filtered volume | K × voxel volume | 320 mm³ |
| Filtered area | Repeat on captured image 17. Multiply selected count by pixel area. | 32 × 1 = 32 mm² |

No matches leave no selected mean or extrema. A fraction needs a finite denominator. Physical filtered size requires complete finite coverage. The unfiltered volume stays at 800 mm³. Use a separate label if the goal is to edit membership.

[CT and PET units](calibrated.md) · [Threshold editing](interval.md)
