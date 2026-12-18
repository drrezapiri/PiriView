# 77.4   Separate names from identities

**Case name** is a display string. Use names such as S04_T0 and S04_T1. **Patient / group ID** can be S04 for both. Check it in **Rename…**. The first proposed file name can include its extension. Edit the top-level proposed name to Case_001 for this course.

![Figure 267. Check the proposed name and patient or group ID separately.](../assets/manual/c-267.png)

For filename-based group suggestions the stem can lose a final underscore and four channel digits. This is separate from mask matching. For DICOM check PatientID and the series identifier fallback. Never share real names or identifiers. **Item actions… → Suggest missing patient/group IDs…** reviews primary-image suggestions for checked image cases with empty IDs. Check suggestions individually. Existing IDs stay in place.

![Figure 268. Re-adding the same Signal file in the same project produced a duplicate source content binding error.](../assets/manual/c-268.png)

**Why a copy can still collide.** The binding uses original file sizes and SHA-256 values plus component information. Its identity survives a path change. A repeated display name can instead refer to different content. Compare case IDs and source digests, then rename for clarity. Add additional segmentations to the original case.

[Correct a case](study8102.md) · [Longitudinal pairing](study10002.md)
