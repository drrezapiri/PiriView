# 61.4   Explain a smaller denominator

Repeat exercises 2, 4 and 8 with **Coarse** and **Partial** in two separate cases. Keep both Sides labels, the full grid and zero adjustments. Generate each at 20 using [exercise 12](lungmake.md). Review masked images at S = 0 and scroll below −8 mm.

![Figure 218. Signal, Coarse and Partial at S = 0. A similar central slice cannot establish whole-volume coverage.](../assets/manual/l-support.png)

| Overlay | Defect / total | Classified mL | PD% |
|---|---|---|---|
| Signal | 3,565 / 80,072 | 160.144 | 4.4522 |
| Coarse | 3,398 / 74,486 | 148.972 | 4.5619 |
| Partial | 3,456 / 51,129 | 102.258 | 6.7594 |

![Figure 219. The three Quick results round independently to one decimal place.](../assets/manual/l-coverage.png)

Coarse spans the same centre limits. Masking its wider grid leaves some interpolation neighbourhoods incomplete at the boundary. Partial removes 28,943 anatomical centres from coverage. Its smaller numerator yields a larger fraction because its denominator falls faster.

If totals appear equal, verify the overlay name and selected result. For an independent check keep file slices k ≥ 24 for Partial. For Coarse, interpolate validity and values separately and require full support.

[Geometry](lunggrid.md) · [Quick result](lungquick.md) · [Reproduce the arrays](lungverify.md)
