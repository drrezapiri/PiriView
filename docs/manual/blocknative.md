# 120.2   Export native images and masks by case

For a data handoff, check A and B in the manager. Open **Advanced… → Export images and segmentations…**. Verify the case count before selecting a destination.

![Figure 403. Two selected cases, a new destination and two independent naming and mask options.](../assets/manual/b-native.png)

1. Choose the selected cases or the whole eligible set. Select **Choose new folder…** and give a new name. Existing folders are protected.
2. Decide whether to include recorded names in filenames and metadata. Enable **Also export one binary mask per label** if individual foreground files are required. The multiclass masks remain available.
3. Click **Export**. Check one folder per case, original-value NIfTI images, segmentation files, label JSON and **case_manifest.json**. Verify A and B against the saved cases.

This command exports data. For continued editing with history, use a [portable project](blockportable.md). For versioned study material use a [published Dataset](blockpublish.md).

[Trace a cohort score back to a pair](blockmatchout.md) · [Test an exported association before reuse](blocknativecheck.md)
