# 14.2   Reproduce a 25-pixel ROI

**Exercise 9 · Check a mean.** Display **Signal.nii.gz** alone, **Ax 33/65**, **Slab Off**. Enable [the extra fields](appearance.md). Use Ctrl+wheel over the brighter peak until individual pixels are easy to locate. The centre reads **Row 122, Col 60**.

1. Select **Polygon ROI**. Include displayed rows **120 through 124** and columns **58 through 62**. Aim halfway between adjacent sample centres around this five-by-five square.
2. Start at the upper left between rows 119 and 120 and columns 57 and 58. Continue to the right boundary between columns 62 and 63, down to between rows 124 and 125, then back left. Press **Enter**.
3. Check **Pixels** first. If it differs from 25, move a vertex or undo and zoom further. A count of 25 alone cannot prove that the square is centred. Check the peak and minimum too.

![Figure 52. This placement includes 25 centres. The span uses the actual vertices. Its displayed value can vary even when the pixel set is identical.](../assets/manual/square.png)

## Calculate the result independently

At offsets x and y in pixels from the peak, each included value is **8 − (x² + y²) / 32**. Each axis uses −2, −1, 0, 1, 2. The average square on either axis is 2. Subtract 4/32 from 8 to obtain **7.875**. A corner gives **7.75** and the centre gives **8**.

Each sample covers 1 mm². Expect **25.00 mm²** and population SD **0.07395**. A wrong result can mean a different slice, a slab or a shifted boundary. Recall the row and inspect it before redrawing.

[Calculation details](arithmetic.md) · [Compare a fused result](pairedroi.md)
