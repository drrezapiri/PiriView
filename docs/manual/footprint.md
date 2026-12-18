# 16.3   Predict the brush footprint

**Brush** paints a freehand path of circular footprints in physical space. **Eraser** uses the same dimensions. Click for a dab or drag with the primary mouse button. Release commits the gesture as one edit. Use the tool button again to return to navigation.

![Figure 65. The Diameter field and highlighted tool specify the next stroke. The circle follows the cursor.](../assets/manual/manualsize.png)

## Diameter and spacing

The initial diameter is 10 mm. The control accepts 0.1–500 mm and remembers changes. A diameter of 12 mm spans approximately 12 pixel steps at 1 mm spacing but only 6 at 2 mm. Discrete centre inclusion and cursor position affect the count. Zoom changes the apparent size. The image boundary clips the stroke.

On Field a coronal stroke spans columns at 1 mm and slices at 2 mm. Check **Ax** after editing in **Cor** or **Sag**. These native MPR edits change one plane per stroke. Switch off a slab and leave oblique mode before painting. In a supported fusion the reference supplies the editing grid. Check membership and inspect on the original as well.

## Choose a fill method

There is no separate spherical volume brush, rectangle stamp or free polygon bucket in Manual. Use repeated strokes, [closed magnetic keys](keys.md), [range selection](interval.md) or [volume growth](seedvolume.md). A rectangle or polygon in Measurements makes an ROI.
