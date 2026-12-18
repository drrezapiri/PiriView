# 86.5   Counts, intensity and distribution

The rows below use the displayed names. V, S and R follow the [scope key](study8604.md). For native slice measurements read positions as pixels. Whole-volume and stack counts use voxels.

| Native scope | Measures shared with individual Statistics |
|---|---|
| V S R | Region positions, Covered samples, Finite samples, Excluded samples, Uncovered positions |
| V R | Volume in mm³ |
| S | Area in mm² |
| V S R | Mean, Minimum, Maximum, Population variance, Population SD |
| V S R | Median, P5, P25, P75, P95, Interquartile range |
| V S R | P1, P10, P90, P99, Median absolute deviation |
| V S R | Population skewness, Population excess kurtosis, Histogram entropy, Histogram uniformity |

Use **CT/PET and histograms → Recorded histogram bins** in the options dialog. Choose 1–4,096. Record the bin count when comparing distribution results. Similar means can mask different distributions. A histogram export can show only recorded data.

Variance uses squared intensity units. Distribution ratios and shape statistics need their own unit definitions. Keep **Unit** with **Value** and check **Status** before combining results. The Population SD within a label differs from the Sample SD across cases.

[Moments](moments.md) · [Histograms](frequency.md) · [Shape measures](study8606.md)
