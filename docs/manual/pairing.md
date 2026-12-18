# 12.1   Prepare the original practice pair

**Exercise 7 · Combine Thorax and Signal.** Use the two original NIfTI files from the tutorial. Save earlier work and begin a separate empty session. Keep the unmodified Quick Start project. In this exercise only, Thorax stands in for a known CT reference so you can practise the CT-based controls.

1. Choose **File → Open… → Add files…**. Select **Thorax.nii.gz** and **Signal.nii.gz**. Leave both as **Image**.
2. Select **Confirm CT modality** for Thorax only. Read the resulting notice. Signal remains a generic scalar overlay. Review, choose **Prepare and preview…**, inspect each source and confirm **Replace workspace** in the empty session.

![Figure 39. Only the Thorax row is checked. Its numerical units are unchanged. This synthetic teaching role does not establish HU.](../assets/manual/confirmct.png)

3. Display Thorax in **Ax** on image 33. Use **Fusion settings → Create fused image…**. For **CT reference** choose Thorax. For **Fused overlay** choose Signal. Give the recipe a distinctive **Series name**, or keep **Fused image** for the example.

## What qualifies?

The first source must be a CT image. The second must be a different scalar volume. A second CT, PET or another eligible scalar file can work. Both need regular three-dimensional geometry and a nonempty frame identifier. Two generic images, a mask, an RGB picture, an existing fusion or a source paired with itself cannot substitute.

> **Stop**   For real files, confirm CT only with reliable source evidence. If Thorax is missing because the Quick Start left the box off, repeat this separate import. A display preset cannot enable the CT role.

[Continue to preview](fusion.md) · [Use this session for MPR](planes.md) · [Alternative DICOM pair](ctpair.md)
