# Sample distributions and source units

N counts region positions. F counts finite samples from the selected source after coverage exclusions. Report both. A nonempty mask may contain no usable intensities. An excluded location is not a measured zero.

| Statistic | Definition for the chosen samples |
|---|---|
| Mean m | Sum the F values and divide by F. Each included position contributes once. |
| Population variance | Sum (x − m)² over all samples x, then divide by F. Units are squared source units. |
| Population SD | Square root of variance, in source units. With one sample, SD is zero. Without samples neither mean nor SD exists. |
| Median and percentiles | Sort values and interpolate at zero-based rank (F − 1) × p. Median uses p = 0.5. Interquartile range is P75 − P25. |
| Distribution | [Histogram](../manual/frequency.md) bins show how counts are distributed. Changing the bins does not change exact [quantiles](../manual/percentiles.md). |

[Worked Ramp](../manual/moments.md) gives mean 45, variance 825 and SD 28.7228. P10 is 9 although the samples occur at increments of ten. A combined stack weights positions. Averaging the displayed slice means can give another value.

**Units follow the numerical source.** A display window does not calibrate CT. For PET, distinguish stored values, activity concentration and [SUVbw](../manual/uptake.md). Missing conversion information can make an uptake metric unavailable. A colour scale alone cannot establish quantitative units.
