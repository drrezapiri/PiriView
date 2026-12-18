# 111.4   Record the histogram once per run

Open **CT/PET and histograms**. Set **Recorded histogram bins** before calculating. The control accepts 1–4,096 and starts at 64 when no earlier setting supplies a value.

![Figure 375. Recording resolution belongs to the calculation. The export can only include what was recorded.](../assets/manual/b-bins.png)

1. Request Histogram entropy and Histogram uniformity. Keep 64 bins. Run A with the original Block and export Histograms.
2. Inspect **histograms.csv**. For 90 to 143 the width is 53 / 64 = 0.828125. The first interval contains one sample, so fraction = 1 / 320 and density = fraction / 0.828125.
3. Check that the bin counts plus underflow and overflow account for the finite samples. The last upper edge is included. Check the edges before matching bin numbers between cases.

For category probabilities p, entropy is −Σ p log₂(p) over positive terms and uniformity is Σ p². A gives about 5.60286 bits and 0.02171875. Repeat with fewer bins to study the effect. Keep both run identifiers. See [histogram display and interpretation](frequency.md).

[Separate shape from signal](blockgeo.md) · [Add a filtered result without changing the mask](blockfilter.md)
