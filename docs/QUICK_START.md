# Your first measurement and segmentation

Use the synthetic Thorax case. At the end you should have a 60 mm reference measurement, a new label and a project you can reopen.

1. [Install and launch PiriView](INSTALLATION.md). Check for **Local workspace (no account)** at bottom right. Start with an empty workspace.
2. [Get the practice files](README.md#practice-files). Extract the ZIP once. Leave the individual `.nii.gz` files compressed.
3. In **Standard Viewer**, press **Ctrl+O → Add files…**. Select `Thorax.nii.gz` and `Regions.nii.gz` together. Set Thorax to **Image** and Regions to **Segmentation only** with Thorax as reference. Leave **Confirm CT modality** clear.
4. Check the names and geometry, tick the review box and choose **Prepare and preview…**. Check the rings and labels on axial **33/65**. If the pairing is correct, confirm **Replace workspace** in this empty session.
5. Choose **1×1 → Ax**. Scroll away and return to slice 33. Choose **Window / Level** and drag horizontally for contrast or vertically for center. Turn the tool off.
6. In **Measure → Distance ruler**, drag from one bright ring center to the other. Expect about **60 mm**. If the value differs, check the plane, spacing and endpoints.

![Ruler joining the two synthetic reference points](assets/manual/targets.png)

7. Choose **Segmentation → Manual → + New segmentation**. Name it Practice. Select the parent, choose **+ New label** and name it Spine. Select that unlocked label. Use a **14 mm Brush** to draw inside the posterior oval. Release to commit.
8. Open **Statistics**. Set **Source** to Thorax, **Region** to **Segment(s)** and select only Spine in Practice. Choose **Whole volume**, **Volume** and **Mean**. Choose **Run**, then **Open results**. Your values depend on the stroke.
9. With 3D support installed, choose the cube icon. Set **3D render → Source** to Regions and choose **Open selected in 3D**. Check both foci, then close the window. [Graphics help](manual/graphics.md)
10. Press **Ctrl+S** and save `Practice.piriview` outside the application folder. Keep the original images in place. Restart, press **Ctrl+Shift+O**, open the project and check the measurement and stroke on slice 33.

[Illustrated walkthrough](manual/start.md) · [Reference values](reference/case.md) · [User Manual](USER_GUIDE.md) · [Recovery](manual/recover.md)
