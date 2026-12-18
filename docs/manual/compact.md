# 19.3   How Compact limits growth

Compact favours a coherent interior near the seed. It may suppress a bridge between touching objects. It can also cut off a genuine long branch. **Shape strength** runs from 0 to 2, initially 1. Raising it penalizes distant voxels more. At zero the intensity and gradient tests remain active. Choose Free to remove the compact test.

## Estimate a boundary

The local search starts with a radius of at least 20 mm or three times the largest spacing, whichever is greater. The box shrinks by a factor of 0.85 until it fits one million positions, or the operation reports a limit. This bound can truncate large structures.

The method smooths intensities with a 0.8 mm Gaussian. It examines 96 directions in 0.5 mm steps, seeking two consecutive departures beyond 2.5 local spreads after the central neighbourhood. Fewer than 48 reliable directions triggers a warning. Below 12, a single seed can fall back to bounded intensity growth. Read the message before accepting.

## Read the extra test

A robust ellipsoid fit estimates size and orientation. Let q be squared distance in its normalized axes, x the source value, y its smoothed value and g the physical gradient magnitude of y. Use local centre m and spread s. Adaptive uses the brush sample. Manual still estimates local contrast for shape from nearby values while retaining your intensity limits. C is the larger of 3s and the 75th percentile of absolute profile departures from m.

> **Compact cost**   0.15 × ((x − m) / (3s))² + 1.5 × ((y − m) / C)² + 0.6 × g / C + 0.3 × strength × q²

The cost must be at most 1 in addition to the ordinary growth requirements. A high gradient, unexpected intensity or distance can exclude a voxel. A smooth appearance alone says little about accuracy.

[Multiple seeds](multiseed.md) · [Observed differences](fourways.md)
