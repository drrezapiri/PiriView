# 111.2   Check the tails and spread of the signal

Select the Basic median and quartiles, then scroll to **Distribution**. Use **Whole volume** and export all recorded results for RefA. Signal values here are arbitrary source units.

![Figure 373. The outer percentiles, shape statistics and histogram measurements can be requested together.](../assets/manual/b-distribution.png)

| Check on 320 sorted values | Expected result |
|---|---|
| P5, median, P95 | 96.95, 116.5, 136.05 |
| Interquartile range | 126.25 − 106.75 = 19.5 |
| P1, P10, P90, P99 | 92.19, 100, 133, 140.81 |
| Median absolute deviation | Median distance from 116.5 = 10 |

For P5 use the [linear interpolation rule](percentiles.md). Position 319 × 0.05 = 15.95 lies between zero-based positions 15 and 16. The ramp is symmetric about 116.5, so [population skewness](moments.md) is zero. Its excess kurtosis is approximately −0.91957.

Select [histogram measures](blockbins.md) with a consistent bin specification. Matching the percentile list alone does not ensure comparable entropy.

[Build a repeatable metric list](blockbasic.md) · [Separate shape from signal](blockgeo.md)
