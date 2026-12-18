"""Shared even-odd polygon rasterization at integer pixel centres."""
import numpy as np

def fill_polygon(coords, low, high, result):
    # Scan-line intersections scale with rows × vertices, not pixels ×
    # vertices; dense freehand contours do not stall the GUI on completion.
    y1, x1 = coords.T
    y2, x2 = np.roll(coords, -1, axis=0).T
    dy, dx = y2-y1, x2-x1
    nonhorizontal = abs(dy) > 1e-12
    for y in range(int(low[0]), int(high[0])):
        crossings = (y1 > y) != (y2 > y)
        xs = np.sort(x1[crossings]+(y-y1[crossings])*dx[crossings]/dy[crossings])
        intervals = list(zip(xs[::2], xs[1::2]))
        horizontal = ~nonhorizontal & (abs(y-y1) < 1e-8)
        intervals += list(zip(np.minimum(x1, x2)[horizontal], np.maximum(x1, x2)[horizontal]))
        line = result[y-low[0]]
        for left, right in intervals:
            a, b = max(low[1], int(np.ceil(left-1e-8))), min(high[1], int(np.floor(right+1e-8))+1)
            if b > a:
                line[a-low[1]:b-low[1]] = True
        # Include exact integer centres on sloping edges, including tips.
        edges = nonhorizontal & (y >= np.minimum(y1, y2)) & (y <= np.maximum(y1, y2))
        border_x = x1[edges]+(y-y1[edges])*dx[edges]/dy[edges]
        integers = np.rint(border_x).astype(int)
        valid = (abs(border_x-integers) < 1e-8) & (integers >= low[1]) & (integers < high[1])
        line[integers[valid]-low[1]] = True
    return result
