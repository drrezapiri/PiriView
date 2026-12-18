# 28.5   Build up a scene one layer at a time

Start with the simplest view that answers your question. Before adding another layer, check whether you can still identify the objects from the back.

![Figure 119. With the outer label hidden, three small pink beads can be separated from the other targets. The same selection can supply a volumetric heatmap.](../assets/manual/z-inside.png)

| Add this | Watch for this |
|---|---|
| Another segment | All selected labels share the same mask grid. Clear a tick to remove one from view without deleting it. |
| Image face | The opaque section can hide surfaces behind it even with no clip. Place the section deliberately. |
| Base and fused volumes | One compatible overlay can accompany the base in Composite. Neither follows the Segment opacity field. |
| Surface heatmap | Scalar colours replace the segment colours. Return Source to Off to see the swatches again. |
| Volume heatmap | Selected labels supply the domain. Surface + Volume retains the coloured meshes too. Hide other volumes to inspect the domain alone. |

There is no layer up/down command. Compare views with and without each layer. To replace the map rather than hide a label, close the window and choose another source.

[Image context](chest.md) · [Quantitative display](spectrum.md) · [Selection rules](scene.md)
