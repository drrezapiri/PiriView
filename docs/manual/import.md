# 3.1   Build an import list

Use **File → Open…** or **Ctrl+O** for images. Use **Open Project…** for saved work. Extract the entire practice ZIP first. Keep each `_labels.json` file alongside its matching image.

## Choose files and roles

1. Choose **Add files…** and select `Thorax.nii.gz` and `Regions.nii.gz`. Alternatively, **Add folder…** searches a folder and its subfolders. For the tutorial, remove Offset, Signal and unrelated entries. To classify several selected rows at once, use **Set selected role…**.
2. Check **Open mode**. **Add to current workspace** retains existing series and settings. **Replace workspace** clears prior series, masks, links and layout state on successful confirmation. Save existing work before replacing it.
3. Under **Open as**, set Thorax to **Image**. Its artificial intensities are uncalibrated. Leave **Confirm CT modality** off. Set Regions to **Segmentation only** and choose **Thorax.nii.gz** as its reference.
4. Read the selected row's details. Verify the grid and the intended association before ticking **I reviewed the coordinate assumptions and every selected mask/image association.** Then choose **Prepare and preview…**.

## Already opened Thorax?

Open Regions separately in **Add** mode. Choose **Segmentation only**, then **Use an already-open image…** and select Thorax. Review and preview the pair. In Replace mode the earlier images are excluded.

## Change your mind

Choose **Ignore** to keep an entry in the list without loading it. **Remove selected** and **Clear list** affect the draft only. **Cancel** exits review. Read notices about missing companions or unsupported objects before retrying. Avoid opening a folder of unrelated subjects together.

> **Check**   A suggested reference is a starting point. Verify the source and the visible overlay even when the filenames match.

[See the example selection](start.md) · [Review the preview](preview.md) · [Format details](../OPEN_IMPORT.md)
