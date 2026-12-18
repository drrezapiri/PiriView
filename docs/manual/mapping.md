# 12.4   Set independent layer displays

Select the fused cell and open **Fusion settings**. Check the view number. The settings here control its appearance. Use **CT window / level…** for the background. **Overlay display** has its own **Min**, **Max**, **Apply** and **Reset**. Enter limits in overlay units. Reset restores the automatic range and retains the colormap.

![Figure 42. The example uses an overlay range of 0 to 8. The colour selector is inactive for the sequential material mapping.](../assets/manual/mapping.png)

## Choose a mapping deliberately

- **PET uptake** uses Grayscale, Hot, Inverse Gray or Rainbow. Opacity increases from zero at the display minimum to the selected maximum opacity at the display maximum. Intermediate values use the clipped fractional position in the range.
- **Scalar / material · sequential** goes from dark brown to yellow. Finite pixels use the chosen opacity even at zero. Background tint is therefore possible.
- **Signed material · blue–orange** separates negative and positive values around neutral zero. Use a range spanning both signs. The limits control each side's saturation.

**Overlay opacity** runs from 0 to 100%. Clear **Show fused overlay** to inspect CT alone. A display limit or opacity change does not threshold or delete samples. For quantitative checks use [a paired ROI](pairedroi.md).

[Curtain comparison](curtain.md) · [PET range](pet.md)
