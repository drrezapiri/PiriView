# 66.2   Apply a saved package once

**Continue exercise 16.** Use Study clean with the original 3,565-voxel defect. Keep the three views and data unchanged while it runs.

1. Select the **Perfusion** entry in Segmentation Results. Choose Study clean in **Postprocessing**. Check **Apply Package** is enabled. An anatomical mask or another POST PROCESS result is ineligible.
2. Click **Apply Package** once. Follow the coverage check and numbered steps. A moving indicator can represent work without a known duration. **Cancel** stops an unfinished run. A changed input, package or workspace can prevent publication.
3. Select the new **POST PROCESS 1** in a clean case. Expect 3,924 low and 76,148 complementary positions. Select the original and confirm it is unchanged.

![Figure 228. The action panel and the new selected entry. Further successful runs receive separate identities.](../assets/manual/l-library.png)

The application library stores postprocessing-packages.json in the current profile’s Qt AppLocalDataLocation. It persists across projects and sessions. The result records a snapshot of the recipe, parent and resolved planes. Later editing or **Delete Package…** affects the library. Existing outputs keep their recorded history.

To remove an output select the intended independent map, check its references and confirm **Delete Result…** only if safe. If the library is unavailable, preserve its file and [check access](lungpackagehelp.md).

[Domain rules](lungops.md) · [Recover results](lungproject.md)
