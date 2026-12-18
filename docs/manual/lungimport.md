# 60.1   Import two anatomical labels

**Lung exercise 6 · Bind Sides to the anatomy.** In an empty local session use **Ctrl+O → Add files…**. Choose the three .nii.gz files in [Pulmonary](lungfiles.md). Leave JSON files beside them.

1. Keep Thoracic as **Image** and tick **Confirm CT modality** for this synthetic CT. Keep Signal as **Image** with CT unchecked.
2. Set Sides to **Segmentation only** and choose Thoracic as its reference. Check the matching status. Read the review text and tick its acknowledgement.

![Figure 212. Roles and reference selection. Sides is associated with Thoracic even though the list also contains Signal.](../assets/manual/l-import.png)

3. Choose **Prepare and preview…**. Verify geometry and label placement. Commit to the empty workspace. In Standard Viewer show Thoracic and expand Sides in **Segments**. Toggle Right and Left one at a time.
4. Inspect the apices, bases and central gap. Count Right 46,996 and Left 33,076 using [Statistics](runstats.md). Their combined volume is 160.144 mL.

For one combined code, select that code when masking. For two codes, tick both explicitly. If a third image appears instead of labels, repeat the import with the correct role. If side names are missing, check the sidecar and codes before proceeding.

[Check mistakes](lungerrors.md) · [Apply both labels](lungmask.md) · [Label maps](labelmaps.md)
