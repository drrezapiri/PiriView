# Choose the right tutorial files

Obtain **PiriView_Tutorial_Dataset.zip** with this manual. Save both locally. In the file manager choose **Extract All** or its equivalent. Select a new folder. Open **00-Start.html** there for local folder links. Keep the unmodified archive as a backup and write your projects and exports elsewhere.

Open only the files for one exercise. A .nii.gz volume stays compressed. A matching _labels.json supplies class information and should stay beside the mask. Choose the numerical image as Image and its map as Segmentation only, then identify the correct primary reference. Check orientation and overlap even when names look plausible.

| Location | Open these together |
|---|---|
| Top level | [Thorax and Regions](../manual/start.md) for a first session. Use [Thorax and Signal](../manual/pairing.md) for fusion. The Signal peak examples are 8 and 5 in arbitrary units. Reference.json contains the original grid and landmarks. |
| Study | [Base, Second and Tracer](inputs.md) form a DICOM exercise with synthetic CT and PET. Keep every file. |
| Lab | [Field and Truth](../manual/lab.md) support mask editing and quantitative work. Add Shift for a separate comparison. Never edit the original reference in place. |
| Stage | [Gradient and Shells](../manual/stage.md) for surfaces, heatmaps and films. Start afresh with Chest, Flow and Pair for fusion and masking. |

[Specialist files](kitmore.md) · [Tutorial catalogue](lessons.md)
