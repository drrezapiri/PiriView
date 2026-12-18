# 37.1   Read a vessel in four views

A vessel can leave one axial slice and return on another. Follow the bright channel, or lumen, through the stack. A **path** is an ordered line you place through that channel. It gives you a direction and a distance from the first point. A segmentation is a set of labelled voxels with a boundary. Many possible paths fit inside one mask.

![Figure 152. The same Aorta narrowing in four cells. Follow the yellow route from P1 at the bottom of the source to the top of the strip, where distance starts at zero.](../assets/manual/v-four.png)

**Upper left** shows the original volume in a coronal plane. **Upper right** is a curved planar reformation (CPR) along the trunk. **Lower left** cuts across its local direction at the yellow marker. **Lower right** is the original axial section. Here the last two sections are parallel but have different orientation and magnification.

Draw from the image alone, ask the tracker to follow image intensities or constrain its route to a selected label. Even a segmentation-guided path is a separate annotation. A line across the lumen and a contour around it answer different questions.

[Practice files](arteries.md) · [Reading a frame](frames.md) · [First measurement](calipers.md)
