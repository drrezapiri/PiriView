# 152.3   Wire the locator to a second model

**Tutorial 28 · Trace every connection.** Use l3.workflow.json and its package draft. Identify the image and label ports on each component before tracing the edges.

![Figure 482. Explanatory connection diagram. The selector receives a 3D image and returns a 2D image. The edge direction distinguishes input and output ports with the same name.](../assets/manual/a-edges.png)

1. Follow **input.image** to **localize.image**. The first component consumes one 3D CT.
2. Follow **input.image** separately to **select.image**. The original intensities are still needed.
3. Send **localize.labels** to **select.labels** on that same grid. The selector looks up a named positive class.
4. Send the outgoing **select.image** to **segment.image**. The second component receives the chosen original plane. It does not receive label values as another intensity channel.
5. Check outputs. **localize.labels** supplies the retained 3D map, **select.plane** the location record and **segment.labels** the plane prediction.

A route from localize.labels directly to segment.image fails the type requirement. Confirm kind, spatial dimensions, ordered channel name, quantity and unit. A labelmap cannot be converted into a CT by changing its port name.

[Read the two-model teaching definition](aijson.md) · [Calculate the chosen plane by hand](aiplane.md)
