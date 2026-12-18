# 73.1   Save and test a reopened case

**Lung exercise 23 · Test what returns.** Start on the uncropped Study Signal with the original at 20 and Study clean applied once. Select POST PROCESS 1. Record the input IDs, cutoff and recipe before leaving.

1. Use **File → Save Project** or Ctrl+S. Choose a new .piriview file. Keep the original NIfTI files and sidecars in place. Close normally after saving.
2. Relaunch locally. Use **File → Open Project…** or Ctrl+Shift+O. Review the intended project and choose **Open**. Verify the workspace, all three series and selected row.

![Figure 256. The reopened case in a smaller window. The masked pair and independent processed entry return.](../assets/manual/l-reopen.png)

3. Check 3,924 low and 76,148 high. In this round trip the maps and associations matched exactly. The live Cutoff returned to the measured minimum −5 even though the generated result used 20. Re-enter 20 before repeating it.

If the set is absent, check [source recovery](recover.md) and reload the exact masked fusion. [Persistence table](lungstore.md)
