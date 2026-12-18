# 26.4   Close, edit and reopen

**Preparing immutable 3D snapshot…** means PiriView is copying geometry, labels and associated arrays for an isolated process. Allow space for temporary files. Use the preparation dialog’s cancellation control if necessary. The source selector and launch actions are unavailable while a scene runs.

**Opening 3D scene…** includes reading the copy, creating a graphics context and preparing the first view. Large grids can show a phase and completed/total updates. New progress restarts the startup timer. In the absence of a ready report or new progress for over 60 seconds, startup can time out.

1. Wait for **3D scene open. Render data is a read-only snapshot.** Resize or maximize the detached window with the desktop controls. Drag the divider to give the view or tabs more room. Scroll a long panel or use its tab arrows.
2. Close with the window close button or **Close 3D** in the main palette. The latter can stop a busy renderer. Finish exports first. Only one scene runs here at a time.
3. Edit the mask in 2D and reopen. Replacement or removal of its array can stop the child with **Segmentation changed. Open the updated segmentation in 3D.** Changes in colour, associations or alignment also warrant reopening. The snapshot does not follow edits live.

If **The source changed while preparing the 3D snapshot. Reopen the scene.** appears, let the edit finish, then reselect the source. Close 3D before removing a series. Review the removal warning about clearing a saved scene.

Valid display settings can return to the project while source revisions match. Save the project separately. Record the camera, pivot and movie settings yourself. Never use temporary scene files as a backup.

[Choose a source](scene.md) · [Save a figure](png.md) · [Recover a project](recover.md)
