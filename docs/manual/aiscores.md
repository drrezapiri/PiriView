# 147.2   Know what the worker returns

| Decision | Behavior for the local predictor |
|---|---|
| Folds and configurations | Exact fold files belong to one compatible configuration per component. Fold logits are averaged. There is no request-time search for the best fold or arbitrary mixing of plans. |
| Precision | Predictor and device determine arithmetic. There is no independent half-precision checkbox or selectable output bit depth for scores. |
| Memory | Patch computation uses the requested device. Accumulation is on CPU, including for CUDA. No transparent switch to CPU after GPU exhaustion. |
| Workers | The launcher owns the process. Native score-to-label conversion requests one Torch thread. This is not a general worker count control. |
| Probability output | The adapter requests restored labels without returning probabilities. No threshold slider or uncertainty volume is produced here. |
| Cleanup | The saved deterministic recipe applies where supported. Additional editing after acceptance is a separate intervention. |
| Files | Job staging is managed. There is no guided prediction output-folder chooser. Save accepted work and explicitly export required masks. |

A 256 × 256 × 160 array has 10,485,760 positions. Four float32 score planes at native size alone need 160 MiB. A finer planned grid, padding, weights, work buffers and other loaded studies add to that. This is storage arithmetic, not a memory guarantee.

[Understand overlapping windows](aiwindow.md) · [Recognize a rejected or limited result](aigridback.md)
