# 88.3   Filter two sources independently

![Figure 303. Two source ranges appear with two ordered roles. Review the role labels each time the order changes.](../assets/manual/c-303.png)

1. In a two-source calculation open **CT/PET and histograms**. Enable **Source range** for the intended role. Select **Original source units** or, only for calibrated uptake, **SUVbw** under **Filter units**.

2. Enter **Minimum (inclusive)** and **Maximum (inclusive)** within ±10¹². A new range starts at 0 and 10. Set the other role separately if required. Choose Filtered measures in Metrics.

3. Compare unfiltered and filtered counts. For Signal values 10, 20, 35, 50 and 55, inclusive limits 20–50 retain three, with mean 35 and fraction 0.6.

For a reconstructed iodine map document the acquisition, reconstruction, rescale and units. Applying the same numeric bounds to two different scales changes the selected subset. Never infer SUV or HU from the channel name.

[Source-range arithmetic](rangefilter.md) · [Check iodine scaling](tenfold.md)
