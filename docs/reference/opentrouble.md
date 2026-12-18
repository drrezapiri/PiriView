# The application or study will not open

| What you see | Likely cause and next step |
|---|---|
| Start opens a different build | Multiple installations can leave similar shortcuts. Inspect the target and About. Back up profiles first. Follow [Windows installation](../manual/install.md) for the intended package. |
| Source launch reports a missing module | The active Python environment may differ from the installed one. Check the selected interpreter against [source installation](../INSTALLATION.md). Optional 3D dependencies are separate from AI packages. |
| A DICOM folder opens as several rows | Series and acquisition properties can differ. Read the [headers](../manual/headers.md) and select the intended reconstruction. Retain all original instances. |
| A compressed image will not decode | Check transfer syntax support and the complete source. Obtain a readable authorised copy. Renaming a file cannot decode it. [Study import](../manual/study.md) |
| A segmentation appears grey | Check [import roles](../manual/readmask.md), integer codes and the primary image. Assign Segmentation only for a labelmap. |
| The mask is remote or reversed | Equal dimensions do not establish correspondence. Inspect origin, directions, spacing and overlap in [geometry review](../manual/geometry.md). Cancel the association if uncertain. |
| A saved case asks for data | A path moved or content changed. Locate the exact original using [source recovery](../manual/recover.md). Do not choose a similar examination. |

[All symptoms](problems.md)
