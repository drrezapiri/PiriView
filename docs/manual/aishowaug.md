# 137.2   See what must move with the target

![Figure 448. Educational illustration from shape_001. Teal and amber contours follow the two classes. This is a geometric example, not a worker output.](../assets/manual/a-transform.png)

Compare the small amber branch in the three panels. Rotation moves both the boundary and the intensity feature. Blur changes the image but leaves the class coordinates alone. If the rotated image retained the original contour, an apparently plausible training pair would give contradictory supervision.

**Spatial changes.** Apply one consistent transformation to all channels and labels. Continuous intensity interpolation and discrete class handling have different requirements. Rotation may crop corners. Scaling can move an edge out of the sampled patch.

**Intensity changes.** Noise perturbs local values. Blur suppresses sharp changes. Downsampling followed by reconstruction removes fine detail. Brightness, contrast and gamma vary the intensity distribution in different ways. A physically quantitative channel may no longer correspond to a measured concentration after such a change.

Decide whether each perturbation represents plausible variation for this task. Compare recipes using the prespecified development split. Do not select the recipe using the fixed ten test subjects.

[Choose a training-time policy](aiaug.md) · [Edit and preserve a recipe](airecipe.md)
