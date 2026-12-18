# 27.2   Navigate and recover the view

Point at the 3D canvas first. A slider, number field or tab can take the same input. Switch off plane and crop handles when practising.

![Figure 112. The same four internal labels before and after a left drag. Watch the cube rotate with them.](../assets/manual/z-turn.png)

| Canvas input | Result |
|---|---|
| Left drag | Orbit the focal point. Dragging the background works too. |
| Middle drag or Space + left drag | Pan. Hold Space before pressing, then release the button before Space. Panning moves the focus too. |
| Wheel | Enlarge or reduce the view. This does not step through slices. |
| Right drag | Change magnification continuously. No object menu opens. |
| Shift + left drag | Pan with the VTK trackball. |
| Ctrl + left drag | Spin about the viewing direction. Use an anatomical view to level the scene again. |
| Ctrl + Shift + left drag | Change magnification with the trackball. |

A plain click does not select a segment for editing. With **Pick center in 3D** armed, a left press picks instead of orbiting. Space-pan takes precedence. [Plane](tilt3d.md) and [crop](boxcrop.md) handles have their own drag targets.

**Lost the scene?** Cancel picking, release modifiers, choose **Fit**, show one checked segment at full opacity and clear clipping. A projection of empty data cannot be recovered by zooming. [Input reference](../reference/controls3d.md)
