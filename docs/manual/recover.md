# 7.2   Locate a missing image

A project can reference external files. When PiriView cannot verify one of them, it asks for the original. A file with the same name or dimensions can contain different information.

## Practise with a disposable copy

1. Extract a second copy of the tutorial ZIP into a new folder. From that copy open Thorax and Regions, draw the ruler and save a new project there. Close the application.
2. In that practice folder only, rename `Thorax.nii.gz` to `Moved.nii.gz`. Leave the project untouched. Launch PiriView and open the new project.
3. In **Locate project images**, select the missing entry. **Continue** is disabled while required files remain unresolved.

![Figure 19. The practice file has moved. Your folder name will differ.](../assets/manual/locate.png)

4. Choose **Locate file…** and select `Moved.nii.gz`. Alternatively choose **Search folder…** and select the small practice folder. The search includes subfolders. Keep detached headers with their companion data.
5. When verification succeeds, choose **Continue** and review the project. Open it and compare the ruler value. Save a separate copy and reopen it to check the new location. Restore the original filename if you intend to use the old project again.

> **Stop**   If verification fails, cancel. Retrieve the exact original from a backup. Re-exporting the image can change its file contents. A visually similar image is unsafe as a substitute.

[Understand references and identity](backup.md)
