# 150.3   Interpret millimetres and missing structures

PiriView compares exposed voxel-face centers in physical space in both directions. **HD100** is the largest nearest-center distance. **HD95** is the linearly interpolated 95th percentile of the combined list. **Surface Dice** is the fraction of total face area within the chosen tolerance across both directions. See [the definitions](study9202.md). Neither ASD nor ASSD is available as a result column.

Cases 004 and 005 have the same overlap Dice of 0.8. At 1 mm tolerance their Surface Dice values are 0.66 and 0.60, with HD95 values of 2 and 4 mm. A distance in voxels would hide this physical difference. Record tolerance and any per-pair exception before comparing methods.

| Situation | Interpretation |
|---|---|
| Reference empty, prediction positive | Overlap and precision zero. Recall undefined. |
| Prediction empty, reference positive | Overlap and recall zero. Precision undefined. |
| Both defined but empty | Dice and IoU equal one. Neither precision nor recall has a denominator. |
| Either surface absent | Distance and Surface Dice unavailable. |
| File, class or computation missing | Preserve the failure reason. Never replace the absent prediction with an empty map. |

Review [Cases 006–010](study9301.md) while reading the inclusion counts. Report the both-empty convention, especially for rare labels.

[Interpret errors in the correct direction](aioverlap.md) · [Export a comparison for another researcher](aiexcel.md)
