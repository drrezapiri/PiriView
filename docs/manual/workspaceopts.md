# 158.6   Specialist settings and resets

| Context | Scope and related controls |
|---|---|
| Vessel path | Set [smoothing](bends.md) on the intended path. Check changes at bends. [CPR field width](widefield.md), [slab depth](depthv.md) and [angle](anglepath.md) apply to the reconstruction. [Display rotation](rollpath.md) turns its presentation. Save the project explicitly. |
| Lung Perfusion | [Volume Selection](lungpair.md) determines the inputs. [Masking](lungmask.md) determines the domain. The [working cutoff](lungcut.md) controls preview and new results. Re-enter it after reopening if needed. A saved [package](recipe.md) requires explicit application. |
| Batch | [Required channels](blocknew.md) belong to the project. [Saved fields](blockfields.md) belong to the case. Record scope and role mapping in [calculation settings](blockpreset.md). Check [export presets](blockprofile.md) separately. |
| AI training | The [engine registration](aiengines.md) selects software. [Representation](aiconfigkind.md), [epochs and batch](aifit.md), [augmentation](airecipe.md) and [partitions](aikfold.md) define a fit. Save the settings before queuing work. |
| Prediction | Folds and cleanup follow the selected deployment. [Device and source](aiguided.md) are run choices. A [workflow revision](aiversion.md) pins the stages. A new default model cannot rewrite those pins. |

When reproducing an older result, use the saved evidence for that calculation. The current preference screen only shows the present choices.

[158.5   Which setting will follow me?](../manual/settingsmap.md) · [159.1   Choose what to save](../manual/saveguide.md)
