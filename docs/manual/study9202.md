# 92.2   Reconstruct the physical distances

Take each binary mask on its own grid. Expose a voxel face wherever its axial neighbour is outside the foreground, including grid edges, disconnected pieces and internal cavities. Use the physical centre and area of each exposed face. Bring both surfaces into a common frame with the approved rigid mapping.

For each centre find the minimum Euclidean distance to any opposite centre. Repeat in reverse. Concatenate the distance lists to form D. Let a be each corresponding face area. These are discrete face samples, not a smoothed mesh.

| Column | Definition and direction |
|---|---|
| HD100 (mm) | max(D). Nonnegative, smaller is better. One isolated piece can dominate. |
| HD95 (mm) | Sort D. At zero-based rank 0.95 × (n − 1), interpolate linearly between neighbours. Nonnegative, smaller is better. Points carry equal weight. |
| Surface Dice | Sum a for distances ≤ t divided by sum a across both directions. Unitless, 0…1, higher is better. |

Both surfaces and a valid relationship are required. No surface means unavailable even for two empty masks. Distance limits can also leave these columns unavailable while overlap remains valid. See [ASD and ASSD availability](blockhd.md) before specifying these measures.

[Surface example](study9203.md) · [Independent algorithm](study9205.md)
