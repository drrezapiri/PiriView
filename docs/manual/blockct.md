# 112.2   Use an inclusive HU range on an eligible source

Start with a verified CT source. Leave these settings off for SignalA, SignalB and SignalC. Open **CT/PET and histograms**, reveal **Show CT range options**, and choose **CT preset**. Review both HU fields.

![Figure 377. Muscle range selected. The PET controls can be visible in the same form.](../assets/manual/b-clinical.png)

| Preset | Inclusive interval |
|---|---|
| Muscle range | −29 through 150 HU |
| VAT range | −150 through −50 HU |
| SAT range | −190 through −30 HU |
| Custom HU range | Enter the lower and upper HU limits. |

On **Metrics** request CT range samples, fraction and the appropriate physical size. For values −150, −50, 0 and 160 HU the VAT count is two, fraction 0.5. With 2 mm³ per voxel the qualifying volume is 4 mm³.

Showing the inputs does not select the measurements or supply calibration. Check [eligibility and support](calibrated.md) case by case. These overlapping numerical intervals cannot assign anatomical compartments.

[Add a filtered result without changing the mask](blockfilter.md) · [Define the uptake-volume rule](blockpet.md)
