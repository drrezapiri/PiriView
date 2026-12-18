# 41.2   Select, hide and remove safely

Each case can hold up to 256 paths. They retain their own identifier, case, source image, frame, shape, physical origin and three axis steps. A segmentation is optional. Paths that touch remain independent, including their points at a common junction.

![Figure 167. Four paths for Aorta. A check mark controls visibility. The highlighted row determines the target of an edit.](../assets/manual/v-list.png)

Click the row to select. In the source image the active route is gold and the others have pale blue centres. Newly completed routes start visible. Uncheck one to clear clutter. Select **Rename path** or double-click the row, enter a nonblank name up to 160 characters and confirm. Use distinctive names even when the program accepts identical ones.

**Delete path** opens **Delete vessel path**. Check the number of saved sections, cell assignments and measurements involved. Choose **No** to retain them. After **Yes**, use **Undo vascular change** promptly to restore dependencies. Save the intended state explicitly.

There is no path colour picker, clone or reverse command here. **Marker color** affects a section. To compare directions, construct and name another route starting at the opposite end. A new beginning changes the meaning of every distance.

If the list looks empty, activate the original image the paths belong to. A derived view or a similar volume can be misleading.

[Saved sections](sectionsv.md) · [Project storage](survival.md)
