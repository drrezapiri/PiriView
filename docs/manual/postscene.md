# 32.2   Open the postprocessed defect in 3D

**3D exercise 21 · Compare a derived segmentation with its parent.** Continue [3D exercise 20](paired.md) with the generated Lung perfusion result selected. Save first. Use a fresh project for matching sequence numbers.

1. Under **Postprocessing → New/Edit Package… → New package**, name it Cleanup. Add just **Remove small islands** with **Add Step**. Choose **True 3D** and **Min. island** 60 mm³. Save and select Cleanup. Choose **Apply Package**. Wait for the new **POST PROCESS** result.
2. Return to Standard Viewer. Choose **3D → Source → Lung perfusion → Open selected in 3D**. Clear clipping and face. Hide volumes and turn Heatmap off. In **Segments** show **Perfusion defect** alone at 100%. Choose Anterior. Save a PNG, then Close 3D.
3. Repeat with **POST PROCESS 1**. Enable **Normal perfusion** too. Select it in Segment and lower Surface opacity to 15%. Leave the red label at 100%.

![Figure 136. The new map in the main selector and both labels in its rendered snapshot. The green layer surrounds two surviving red objects.](../assets/manual/z-result.png)

If the new map is missing, verify that Apply Package completed on the generated result. Editing a label with ordinary Apply follows a different path. If the red objects vanish, uncheck green, clear the clip and Fit. [Check counts](postcheck.md) · [Package controls](packages.md)
