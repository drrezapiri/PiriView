# 79.3   Decide which channel supplies the values

![Figure 276. Two roles are initially checked. The mask selects positions and the ordered sources supply separate values.](../assets/manual/c-276.png)

The project requires every declared role on each image-bearing case. Each original needs a unique binding. Names differing only in case collide. Match required role spelling exactly. Additional channels can be present without being required. There is no optional-channel checkbox. Registration suggests roles in order and then channel numbers. Always inspect the image description.

**Source channel roles (ordered)** collects available roles across selected cases. Check the ones to sample. Drag to change order. The first two checked roles receive the two source-range controls. Changing order does not repair incorrect case bindings. A selected role missing in one case can fail that case. Analyse compatible subsets separately.

For CT/PET keep ct and pet consistent. For anatomical CT with synthetic iodine use ct and iodine, record the map scale and preserve uncertain units. For soft and sharp reconstructions use reconstruction-specific names. Two lists with a CT at position one can still describe different kernels, phases or physical examinations.

[Range controls](study8803.md) · [Structure changes](study8102.md)
