# 86.6   Lengths, geometry and slice indices

These 19 measures require **Whole volume**. Use V even if the longest extent appears to lie inside a short range. Restricting the grid can change the object’s extremities.

| Family | Measures shared with individual Statistics |
|---|---|
| Axial | Axial maximum length, Axial perpendicular width, Axial maximum slice |
| Coronal | Coronal maximum length, Coronal perpendicular width, Coronal maximum slice |
| Sagittal | Sagittal maximum length, Sagittal perpendicular width, Sagittal maximum slice |
| Box | 3D oriented-box long axis, 3D oriented-box intermediate axis, 3D oriented-box short axis |
| Centre | Centroid X (LPS), Centroid Y (LPS), Centroid Z (LPS) |
| Shape | Voxel-face surface area, Maximum 3D diameter, Voxel-face sphericity, Surface-to-volume ratio |

Lengths and physical coordinates use millimetres. Area uses mm² and surface-to-volume ratio uses inverse millimetres. Sphericity is dimensionless. The maximum-slice metrics record a **zero-based** native index. Add one before using that index in the one-based slice controls.

An individual object’s surface area is different from a distance between two boundaries. Choose [Segmentation comparison](study8901.md) for the latter.

[Dimensions](dimensions.md) · [Shape definitions](surfacearea.md) · [Filter eligibility](study8607.md)
