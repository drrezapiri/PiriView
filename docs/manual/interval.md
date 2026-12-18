# 17.1   Choose intensity limits

Use the [empty setup](lab.md). Select Isolate and choose **Semi-automatic**. Move the pointer across Field. Read the value at the bottom of the window. Both upper circles read 100. Background is −500. **Intensity range** includes both endpoints. Start at 98 to 102.

![Figure 68. The threshold brush paints only eligible pixels under the stroke. The small circle remains untouched.](../assets/manual/brushrange.png)

## Decide where to test

Choose **Threshold brush** to restrict a freehand stroke. Set **Diameter**, activate Brush, drag across the larger circle’s edge and release. The part over background should vanish from the stroke. **Eraser** removes matching pixels of the active label. Esc cancels a pending stroke. Undo before trying the next exercise.

Choose **Threshold · slice / 3D** to test every eligible position in a specified extent. Editing the two numbers alone does not commit a mask. There is no separate live global preview here. Apply on one slice and undo before expanding. The preview switch under Seeded grow · 3D belongs to a different tool.

## Read the source

Changing WL or WW can hide an edge while leaving the test unchanged. Use the actual numerical source units. The scalar fields accept endpoints from −10¹² to 10¹². Replace the initial −1000 and 1000 with a meaningful range, smallest first. In a supported fusion enable **Use background**, **Use overlay** or both. Each enabled source must pass its own inclusive limits at the mapped location. Keep at least one enabled and review alignment.

[Compare ranges](rangecheck.md) · [Fusion checks](alignment.md) · [Source values](sampling.md)
