# 9.1   Open and inspect a DICOM study

**Exercise 1 · Inspect a study.** Extract the practice ZIP. Start in an empty **Standard Viewer**. Use only the **Study** subfolder. It contains two computed tomography (CT) series and a simulated positron emission tomography (PET) series. PET appears as PT in the series list.

1. Choose **File → Open… → Add folder…** and select Study. Subfolders count. Look for three rows. To build the same list in stages, add Base, Second and Tracer separately in this window.
2. Select each row. Read its source details. Keep all three as **Image**. Check **Open mode**. Save any existing work before replacing it.

![Figure 22. The pending list groups 51 DICOM files into three series. A row represents more than a single slice.](../assets/manual/study.png)

3. Review the coordinates, tick **I reviewed the coordinate assumptions and every selected mask/image association.** and choose **Prepare and preview…**. Select each series in turn. Scroll through the centre. Expect 25, 25 and 13 images respectively.
4. Choose **Replace workspace** in the empty session. Select **1×1** and double-click the first CT thumbnail. Check **Ax** image **13/25**. Look for two bright-centred rings. Right-click its thumbnail and open **Series details…**.

> **Check**   If you see extra series, you may have added the parent folder. Cancel the preview, use **Clear list** and select only Study. A single Tracer file is correct. It contains 13 frames.

[Read the header](headers.md) · [Compare the two CT series](compare.md) · [Open a mask](import.md)
