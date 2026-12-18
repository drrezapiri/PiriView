# 14.3   Interpret area, axes and intensity

## Count the samples

For ordinary Standard Viewer planes, including oblique stacks, PiriView tests plane pixel centres within the region's bounds. A circle or ellipse uses its physical radii. A polygon or freehand path uses the even–odd crossing rule. Multiple included contours are combined by union. Overlap counts once. Avoid self-crossing outlines.

Area equals the included count times the area of one plane cell, computed from the magnitude of the cross product of the row and column steps. On orthogonal axes this is spacing multiplied by spacing. The same 25 samples would occupy **50 mm²** on a 1 × 2 mm grid. Circle area can differ from π times the squared radius because edge pixels are whole. A separate derived plane can use analytic contour area. Curved surfaces have other metrics.

## Read the axes

**Longest span** and **Perp. width** use contour geometry. Circles and ellipses use their principal diameters. For a polygon the longest span joins the farthest pair of outer vertices. Width uses the widest continuous perpendicular section found along that direction. A span can cross a gap between components. It need not follow a curved boundary or pass through a chosen centre.

## Check the denominator

PiriView uses finite scalar plane samples. Mean is their sum divided by their count. SD is the square root of the mean squared deviation from that mean, dividing by N. For [the square](square.md), squared deviations sum to 0.13671875. Divide by 25, then take the square root to obtain 0.073951.

The range shows the smallest and largest finite values. If some samples are missing, **Finite** reports the usable subset. Zero usable samples leave no intensity estimate. The area can still be valid. Median and the 5th, 25th, 75th and 95th percentiles are computed by linear interpolation internally. They are outside the standard overlay choices.

Lengths and areas display two decimal places. Intensities use four significant digits. Retain the source units. An ROI bounding rectangle above 16,777,216 plane pixels exceeds the statistics limit. Use a smaller region.

[Set label fields](appearance.md) · [Projection effects](slabs.md)
