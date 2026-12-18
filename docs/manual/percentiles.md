# 25.3   Reproduce the percentiles

Use the same finite Ramp values as [the mean example](moments.md). Sort them from low to high. For percentile p expressed as a fraction, calculate h = (F − 1) × p. Start counting at zero. Let j be the integer part of h and w the fraction. Interpolate between x[j] and the next sample with weights 1 − w and w. At the final position reuse the last value.

| Measure | Ramp result in source units | Meaning |
|---|---|---|
| P1 and P5 | 0 and 0 | Both lie in the first block of 40 zeros. |
| P10 and P25 | 9 and 20 | P10 falls between two occupied levels. |
| Median | 45 | Halfway between sorted positions 199 and 200, holding 40 and 50. |
| P75 and P90 | 70 and 81 | The upper quartile and upper tenth boundary. |
| P95 and P99 | 90 and 90 | Both lie in the last block. |
| Interquartile range | 70 − 20 = 50 | Width of the middle half. |
| Median absolute deviation | 25 | Median of absolute distances to 45. No scale multiplier. |

At P10, h = 399 × 0.1 = 39.9. A 90% step from 0 to 10 gives 9 even though there is no voxel at 9. These are exact type-7 quantiles, independent of histogram bin width.

With one value all percentiles equal it. With none, no percentile is defined. The calculation can report a resource limit instead of approximating. The default exact-sample limit is 8,388,608 and the working-memory limit can intervene earlier. Report any changed region if you reduce the scope.

[Histogram](frequency.md) · [Adaptive sampling](estimate.md)
