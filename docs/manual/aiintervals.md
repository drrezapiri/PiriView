# 137.4   Set meaningful perturbation ranges

The first interval is the initial custom setting. The second gives editable limits. Probability is per opportunity. A probability of 0.2 means about 20 applications in 100 independent opportunities in expectation, with no fixed quota.

| Operation | Initial range and probability | Allowed range |
|---|---|---|
| Rotation | −15 to 15°, 0.20 | −180 to 180° |
| Scaling | 0.9–1.1, 0.20 | 0.1–3 |
| Gaussian noise | SD 0–0.1, 0.10 | 0–10 |
| Gaussian blur | Sigma 0.5–1 voxel, 0.20 | 0–10 |
| Brightness adjustment | Factor 0.75–1.25, 0.15 | 0.01–10 |
| Contrast adjustment | Factor 0.75–1.25, 0.15 | 0.01–10 |
| Gamma adjustment | Exponent 0.7–1.5, 0.30 | 0.01–10 |
| Low-resolution simulation | Scale 0.5–1, 0.25 | 0.1–1 |

Increasing noise SD or blur sigma strengthens the effect. Moving a factor or exponent away from one generally increases the change. A smaller simulated scale removes more detail. Raising probability increases exposure and often CPU work. More transformations may need extra temporary buffers. The recipe supports up to 64 ordered operations. Start with a short list and preserve the order, including disabled entries.

[Edit and preserve a recipe](airecipe.md) · [Read the readiness panel](airun.md)
