# A scene or specialist result is unexpected

| What you see | Likely cause and next step |
|---|---|
| 3D does not open or looks blank | Check the selected source, [startup requirements](../manual/startfail.md), layer visibility, cut and crop. Restore the camera fit before altering the segmentation. [Blank scenes](../manual/black3d.md) |
| Left and Right disagree | The preset names and near orientation cube face can disagree. Compare the [2D orientation markers](../manual/orbit.md) before labelling a figure. |
| The video is missing | Check the chosen folder, encoder availability, frame settings and cancellation. A preview is not an output file. [MP4 recovery](../manual/filmfail.md) |
| A vessel route is described as Manual | A CT-generated path can show a misleading tooltip. Keep the actual [generation method](../manual/ctroute.md), source and accepted control points in the study record. |
| CPR looks broken or clipped | Review path bends and gaps on the original. Check [field limits](../manual/fieldlimits.md) and [sampling angle](../manual/anglepath.md). Zoom cannot recover anatomy outside the reconstructed field. |
| The lung percentage changes after reopening | Distinguish the saved class map from the live cutoff. Re-enter the [recorded value](../manual/lungproject.md) before generating again. Check the selected map and valid coverage. |
| Lung AI does nothing | The workspace entry is a placeholder. Use [main-window AI](../manual/aichoice.md) only for compatible inputs. |

[All symptoms](problems.md)
