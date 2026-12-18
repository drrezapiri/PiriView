# 53.1   Save and verify a vascular project

**Exercise 23 · Reopen your work.** Start with Aorta.nii.gz, AortaMask.nii.gz and the four named paths from [Exercise 7](manypaths.md). Create the two trunk measurements from [Exercise 19](calipers.md). Keep a straightened view, an orthogonal section and a projected view.

1. Finish drawing, accept any wanted proposal and apply pending edits. Check **Unsaved vascular changes**. Choose **File → Save Project** (Ctrl+S) and save as **Artery.piriview**. Wait for **Vessel paths saved**.
2. Record names, visibility, section positions and measurement values. Leave Vascular and return. Reopen the sections. Close the saved project and use **File → Open Project…** (Ctrl+Shift+O). Review the files and open it.
3. Select the original Aorta and expand **Pathlines**. Reselect **Trunk** and check **Measurements**. Verify that Lumen is present and the saved cells rebuild.

![Figure 198. Reopened project. The four names survive. Click Trunk again to work with its measurements.](../assets/manual/v-reopen.png)

The replay restored all four routes, three cell definitions, the saved section, both measurements and the original mask. The active path selection was empty. If a route seems missing, first check the source cell.

Save retains changes on successful completion. Discard abandons unsaved work on departure. Cancel stays in the case. Finish or cancel unfinished paths before trying to save. Keep the source files with the project.

[Persistence table](survival.md) · [Resolve missing files](recover.md)
