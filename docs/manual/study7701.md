# 77.1   Assemble one folder per examination

**Batch exercise 3 · Build an unambiguous file list.** Work in an extracted copy of Batch/Cases. This arrangement is one convenient layout.

1. Open **Add items… → Add files…**. Browse to Case_001. Identify four .nii.gz volumes and two adjacent label dictionaries.

2. For the main study choose Case_001_Signal.nii.gz, Case_001_Reference.nii.gz and Case_001_Prediction.nii.gz together. Keep the JSON files beside them. Reserve CT for the two-channel lesson.

3. For this inspection cancel the picker. Repeat the check for Case_005. Use the same three suffixes.

![Figure 265. Qt file selection on Linux. On Windows use the system picker and Ctrl-click the three volumes.](../assets/manual/c-265.png)

**Check.** Twelve folders contain 72 files. If you see only an archive, extract it. A recursive scan of the parent also finds CT and can propose extra cases. Cancel before adding and narrow the selection.

[Matching rules](study7702.md) · [Input formats](study7703.md)
