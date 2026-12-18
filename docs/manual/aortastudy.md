# 54.2   Aorta study · build and correct the paths

**Exercise 21 · Part 1 of 3.** Start a fresh editable case with Vascular/Aorta/Aorta.nii.gz and AortaMask.nii.gz. The question is whether two section measurements recover the known central narrowing when branches and a bright patch complicate the image.

1. Use **File → Open…**, assign Image and Segmentation only, review the reference and complete import. Set Cor 65, Ax 105, Sag 65 and a second Ax 105. Select **Vascular**. Hide Lumen.
2. In **Pathline Generation → Manual**, make a vertical path on the coronal view through Ax 9, 105 and 201. Choose **Finish Path**. Rename it **Trunk**.
3. Select **Pathlines → Edit selected path**. Check Point 2 on both long views. If displaced, Ctrl+drag it to the centre with **Precise**. Choose **Smooth Path**. For collinear controls the length stays near 96 mm.
4. Add and name Left, Right and Anterior from [the branch coordinates](manypaths.md). Reselect Trunk. Keep the branch rows checked for orientation.

![Figure 201. Two stages of the manual trunk. The lower fork does not require the trunk to switch branches.](../assets/manual/v-trunk.png)

Check P1 is inferior. If reversed, start a new named trunk in the intended order. A reversed route would move the 24 mm reference to the other side of the waist.

[Continue to section measurements](aortameasure.md)
