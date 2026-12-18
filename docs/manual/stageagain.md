# 71.2   Check the derived scene against its parent

Use the two [Stage maps](chestrepeat.md) immediately after the calculations. Do not export and reimport a simplified mask before this check. The association with both masked numerical sources is part of the exercise.

1. In Standard Viewer use **3D → Source**. Choose Lung perfusion, then **Open selected in 3D**. Show only Perfusion defect at full opacity, with volumes, Heatmap and clipping off. Use Anterior.
2. Close 3D. Repeat with the independent **POST PROCESS 1**. Fit each view. Compare the two main objects and search above and below them for small pieces.

![Figure 252. Newly rendered Stage pair. The two small components in the first scene are absent in the second. Fitting can change magnification.](../assets/manual/l-repeat.png)

The generated and processed scenes both opened through the temporary scene data path on the Linux software renderer. The native arrays retain the same 93 × 59 × 93 grid and the same two main objects. A change in the fitted picture alone cannot establish shrinkage.

If “Invalid temporary 3D volume” appears, preserve the project and error text. Test the original and the processed map separately, check the installed build and try **Open test scene**. Record runtime and source geometry without sharing sensitive files. Reclassifying the data is unnecessary for a launch failure.

[Launch diagnosis](startfail.md) · [Pulmonary in 3D](lungscene.md)
