# 32.5   Find a cavity before filling it

**3D exercise 23 · Separate a real hole from a viewing effect.** Load [Lab/Field and Truth](lab.md) afresh. Open Truth in 3D. Show only Repair. Hide volumes and heatmap. Keep smoothing Off and reduction 0%.

1. Turn off both cut switches. Inspect the spur and the two small detached components. In **Cut plane** select Segmentation labels, Axial 17/33. Enable **Clip all layers** without a face. Turn to look into the opening from below.

![Figure 139. The intact boundary and the opened surface. Seeing the far wall through a cut does not tell you which voxels were filled.](../assets/manual/z-cavity.png)

2. Turn on **Show cut face**, Selected segments only. Inspect the square void. Close 3D. Follow [Remove small then Fill holes](clean.md) on Repair at 60 mm³ and All holes. Reopen Truth and repeat the same cut.

![Figure 140. Original and edited label faces. The central hole closes. The notch connected to the outside remains.](../assets/manual/z-repair.png)

Expect 7,710 − 28 + 108 = **7,790** voxels. If the hole remains, check True 3D and the hole limit. Undo the two edits to restore the baseline. [Numerical comparison](comparevol.md)
