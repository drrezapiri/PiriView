# Adding image types

## Extension boundaries

| Concern | Owner | Required behavior when extended |
| --- | --- | --- |
| Image identity and meaning | `core/` typed models, populated by `imaging/` | Distinguish acquisition modality, image kind, measured quantity, units, component identity, and source/derivation references. Unknown or conflicting metadata stays explicit. |
| Decoding and calibration | `imaging/` | Preserve source references and applicable per-frame transforms. Track which value mapping has actually been applied. Never attach units from an unapplied mapping or apply a transform twice. |
| Components and dimensions | `imaging/` | Partition compatible spatial volumes by relevant image type, energy, material, time, or other dimension. Give each selectable component a stable identity within its source series. |
| Spatial matching | `imaging/` geometry services | Match patient positions using explicit compatibility and coverage rules, independent of intensity units and colormaps. |
| Viewport selection and display parameters | Nav2 through `NavigationService` | Own component selection and per-cell parameters. Preserve explicit cell IDs and visible-cell eligibility across all four layouts. |
| Display and tools | `rendering/`, application services, thin UI | Select appropriate display/measurement capabilities from image semantics and geometry, rather than adding a growing list of modality checks in widgets. |
| Quantitative results | `measurements/` using imaging values | Read calibrated scalar values with explicit quantity/units and provenance. Never measure the colorized uint8 display buffer. |
| Restorable sessions | `project/` | Round-trip source/component identities, semantics, value-mapping choice, and viewport parameters with explicit schema migrations when introduced. |

Use small typed models and public service APIs. Add an adapter or strategy when a
concrete new format or behavior needs one. No general plugin-discovery framework
is required now. Reuse range/colormap calculations where their semantics match,
while keeping acquisition interpretation and quantitative calibration in imaging.

Validate with synthetic inputs covering missing metadata, swapped orientation, conflicting rescale information and mismatched frames. Check [import](OPEN_IMPORT.md), persistence, exports and real source-value sampling together.
