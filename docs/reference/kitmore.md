# Specialist data and intentional errors

| Folder | Intended use and precautions |
|---|---|
| Vascular | Each [vessel case](../manual/arteries.md) has its own image and matching Mask. Begin with Straight. Keep the other geometries in separate sessions. |
| Pulmonary | [Thoracic, Signal and Sides](../manual/lungfiles.md) supply the CT background, analysis layer and two lung labels. Later, Coarse, Partial, Tenfold and Shift test specific changes. Expected is a reference. |
| Batch | [Twelve cases](../manual/study7503.md) include Signal, simulated CT, Reference and constructed Prediction. Keep the case number fixed. Batch/Examples contains recorded workbooks and CSV packages. |
| Blocks | [Three cases](../manual/blockfiles.md) A–C contain a Signal and two readers’ maps. The larger class has a different name in C. Channels is a separate project. |
| AI | [Development and HeldOut](../manual/aisplit.md) contain 50 and ten distinct subjects. subjects.csv records an example design. Design contains unresolved JSON examples. There are no trained weights. |

**Keep separate.** Top-level Offset is displaced by 400 mm. Pulmonary/Offset and Repair demonstrate alignment and content problems. Use Batch/Practice_errors and Blocks/Challenges individually on disposable copies. Do not mix them into an ordinary import.

**Reference values.** Use the relevant folder’s Checks.json, the original Reference.json or the worked tables. These describe specific constructed inputs. A mask you have edited can legitimately give different results.

[Generation notes](kitbuild.md) · [Tutorial catalogue](lessons.md)
