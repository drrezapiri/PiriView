# 62.4   Recover a missing preview or range

Use the message beside the affected control. Save established results before recreating a derived set. These checks deliberately prevent a new calculation against unverifiable inputs.

| Message or key phrase | Recovery |
|---|---|
| Use Mask Volumes with an anatomical lung segmentation first | Reload the reviewed pair. Select the anatomical labels and create both masked layers together. |
| Masked Fusion sources are unavailable | Check referenced files and the current fusion. Reload the original saved result. |
| The Fusion layers do not share verified MASK-01 anatomical provenance | Two separately masked images cannot substitute for the jointly created set. Repeat Mask Volumes on the original fusion. |
| The copied anatomical segmentation is missing | Restore the saved set or recreate it. A same-named independent mask has a different identity. |
| Anatomical grid no longer matches, or labels have changed identity | Check geometry and codes. Reapply the intended selection from a verified original. |
| No approved physical mapping | Review sources and alignment before deriving another set. |
| No finite Overlay samples fall inside the applied lung labels and valid coverage | Inspect overlap and finite values in both sources. A different cutoff cannot create samples. |
| Select a Lung image view for preview | Activate one of the three loaded images. Restore the native plane and valid geometry. |
| Choose a finite cutoff | Enter an ordinary number inside the measured limits. |
| Sources or segmentation changed | Let other edits finish. Check range and cutoff again before generating. |

During inspection-only access use permitted review controls. Reopen with authorized edit access to generate a segmentation. For insufficient memory, preserve the project and close unused cases before retrying.

[Check coverage](coverage.md) · [Return to Threshold](lungcut.md) · [Reopen sources](recover.md)
