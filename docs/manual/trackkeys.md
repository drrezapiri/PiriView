# 27.4   Recognize renderer keyboard commands

**Try a wireframe.** Use Stage/Gradient with the Branch label alone as in [Exercise 1](firstscene.md). Hide plane and crop handles. Click in the canvas, then type a lowercase w without modifiers. Look for thin triangle edges. Type s to recover the shaded surface.

![Figure 114. The same visible branch with wireframe enabled through the renderer. Zoom into the triangular pattern. The mask still contains 10,196 voxels.](../assets/manual/z-wire.png)

The canvas passes character events to VTK. The following responses were checked with the supplied trackball style and VTK 9.5.2. Desktop focus, Qt and native widgets can intercept keys. These changes are outside the saved display controls.

| Key | Renderer response |
|---|---|
| w or s | Wireframe or surface representation for scene actors. Use s before export. |
| r | Reset the camera framing. Use PiriView Fit to restore its overview and centre. |
| p or f | Pick and outline a prop, or fly toward a picked point. For movie framing use Pick center in 3D instead. |
| 3 | Toggle renderer stereo. Press again if colours double. This is separate from the CT projection modes. |
| q or e | Send an interactor exit request. Use the window close button or Close 3D for normal shutdown. |

If a stray outline or changed display persists, close and reopen. [Input reference](../reference/controls3d.md) · [Surface controls](triangles.md)
