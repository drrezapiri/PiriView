# 33.3   Save and reproduce a PNG figure

**3D exercise 25 · Save a reproducible view.** Use Stage/Gradient with Shells 2–5. Return to the [custom curve](curve3d.md), 0–120, Original resolution. Use Surface + Volume and 25% All surfaces. Choose Anterior.

1. Pause rotation. Hide crop and plane handles. Reset the centre marker before setting the final angle. Keep the cube and quantitative legend visible. Resize the canvas for the desired aspect ratio and check all margins.
2. Choose **Save PNG** below the view. Select a writable folder and a new filename such as Gradient-front.png. Open the saved file independently and inspect both ends of the scale.

![Figure 143. A saved 840 × 620 RGB render. Faint lit edges and an interior field are both visible. The side panel is outside the capture.](../assets/manual/z-dual.png)

3. Record the source, labels, orientation, framing, range, units, opacity nodes and grid. The PNG text field **PiriView3D** contains JSON including software versions, UTC capture time, size, scene name, state and available scalar details. It omits the camera pose. Re-encoding can strip it.

If you omit the suffix PiriView adds .png. Other suffixes are rejected. Saving can replace the selected file via a temporary .png.tmp sibling. Use a unique name. There is no separate DPI, alpha background, annotation or mesh export control. Check names and metadata before sharing.

A system screenshot can include the surrounding controls and identifiers. Use [segmentation export](writeout.md) to preserve labels. A PNG or MP4 contains pixels. Neither provides an editable mask or mesh. [Export a rotation](writefilm.md)
