# 21.5   Fill only an enclosed cavity

Start with [Repair](processing.md). Choose **Fill holes → True 3D**. Set **Max. hole** to zero, displayed as **All holes**. Apply once.

![Figure 89. Original and filled. The internal void gains 108 voxels. The notch connected to the outside remains.](../assets/manual/filling.png)

The tool finds background components using shared edges in 2D or shared faces in 3D. A route to the boundary disqualifies a component. An isolated internal gap can be filled subject to other labels and locks. This increases or preserves the count. Small real cavities may disappear.

## A physical size test

Repair’s void occupies 108 × 2 = 216 mm³. Its complete fill gives 7,818 voxels or 15.636 mL. Undo and try **200 mm³**. This excludes the cavity. At **216 mm³** equality qualifies. Raising a positive maximum admits larger voids. Zero has the special unlimited meaning. The field accepts 0–1,000,000,000.

With **Current slice** or **Every slice (2D)** the maximum is in mm². An apparent ring can be open at a different depth. **All 3 planes** fills successively in three directions using each plane’s area. That can seal a tunnel which True 3D would leave open. Use the full volume for enclosed cavities and inspect orthogonal planes.

Undo to restore the baseline before the [two-step exercise](clean.md).
