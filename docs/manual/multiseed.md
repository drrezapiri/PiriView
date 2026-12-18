# 19.5   Refine a preview with several seeds

Start with the last [four-mode trial](fourways.md) in preview. Keep the same active image and label.

1. Click again near Row 69, Col 72 on the bright side of Target. Wait for recomputation. Select each list row to inspect its range. Avoid placing a new seed across the bridge.
2. Use **Undo last seed** to remove the most recent point. With palette focus, **Ctrl+Z** first handles pending Smart seeds. **Remove selected seed** removes the highlighted one, even if it came first. Recheck the recomputed preview.
3. Choose **Cancel preview** to discard all proposals. To keep them choose **Accept preview** once. Only then does ordinary Undo remove the combined segmentation edit.

![Figure 79. Two seeds on different parts of the same target. The lower controls act on the pending list.](../assets/manual/secondseed.png)

## Why the first boundary can change

The list accepts up to 32 distinct seed locations. Free uses the eligible connected sets. Changes share one volume allowance in seed order. Overlap does not spend it twice. In Compact, usable boundary samples contribute to a shared ellipsoid centred at the mean seed position. The fit limits distant samples at the 85th percentile of radial distance and uses covariance axes, expanding to accommodate the seeds. A second seed can therefore alter the first boundary. No reliable samples means bounded intensity fallback.

Preview can highlight only proposed changes on the displayed plane. The accepted label also shows existing voxels. Compare the same slice with the same visibility and wait after changing settings. If the target changes, start again.

[Estimate corrections](estimate.md) · [Adjust contacts](leak.md)
