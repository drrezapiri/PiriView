# 25.2   Interpret the mean and variation

Use all **F finite samples** in one region, source and scope. No display weighting is applied. Whole-volume statistics pool positions, so unequal slice counts matter. A mean of slice means generally gives a different answer.

On Field the Ramp intensities are 0, 10, 20, …, 90. Each occurs 40 times. Let x be a value, m the mean, d = x − m and s the population SD. U denotes the recorded source unit, arbitrary in Field.

| Displayed measure | Formula and interpretation | Ramp |
|---|---|---|
| Minimum and Maximum | Lowest and highest finite x, sensitive to isolated extremes | 0 and 90 U |
| Mean | Σx / F, the balance point | 18,000 / 400 = 45 U |
| Population variance | Σd² / F, spread in squared units | 330,000 / 400 = 825 U² |
| Population SD | Square root of population variance | 28.7228 U |
| Population skewness | Mean of (d / s)³, signed asymmetry | 0 within rounding |
| Population excess kurtosis | Mean of (d / s)⁴ minus 3, relative tail weight | −1.22424 |

The denominator is **F**, including for one finite sample, when variance and SD equal zero. With constant values s = 0, standardized shape moments are undefined. With no finite observations all these intensity measures are unavailable. Inspect missing reasons before interpreting an apparent gap.

The sum 18,000 is a reproducibility check. There is no separate general Sum checkbox. A displayed rounded mean multiplied by F can lose precision. Use exported values or the original samples for exact checks.

[Robust summaries](percentiles.md) · [Compare edited labels](comparevol.md)
