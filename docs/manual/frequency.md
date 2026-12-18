# 24.5   Read a histogram without changing the data

Choose the whole-volume Ramp row in [Open results](resultswindow.md). Expand **Histogram**. The example uses 64 equal-width bins. All ten intensity levels have the same frequency.

![Figure 104. Each occupied bin contains 40 of the 400 samples. The gaps are empty bins between discrete levels.](../assets/manual/distribute.png)

| Vertical axis | Calculation for one occupied bin |
|---|---|
| Count | n = 40 samples |
| Fraction and Percent | p = n / F = 0.1, or 100p = 10% |
| Density | p / bin width. For width 90 / 64 this is 0.07111 per source unit. |

**Cumulative** adds counts or fractions through the current bin, starting with underflow. Density cannot be cumulative. **Summary markers** shows available mean, median and selected percentiles. **Custom view range** zooms horizontally without changing F or recalculating the statistics. **Reset / Auto** restores the recorded presentation. **Bins** can combine adjacent bins up to the recorded count. New finer bins require new data processing.

## Distribution metrics

For the recorded histogram count values below its lower edge as underflow and above its final edge as overflow. The last bin includes the upper edge. Each outside category contributes its own probability. Use finite F throughout. With no finite observations the distribution is unavailable.

**Histogram entropy** = −Σ p log₂(p) over positive probabilities = log₂(10) = 3.32193 bits. **Histogram uniformity** = Σ p² = 0.10, dimensionless. Coarser binning can merge peaks. Compare recorded binning across runs before interpreting either metric.

[Percentiles](percentiles.md) · [Filtered summaries](rangefilter.md)
