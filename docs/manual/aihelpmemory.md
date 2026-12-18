# 156.2   Resolve device and storage failures

**Automatic selects CPU.** Compare the installed package variant, current device evidence, training preference and prediction selector. If CUDA is unavailable in this interpreter, changing the prediction index cannot supply a GPU-enabled framework. See [the driver and runtime](aipackages.md).

**Insufficient GPU memory.** Identify the failed device and operation. Close competing jobs if appropriate. For training, consider an explicitly smaller batch in a separate configuration. For inference the training batch setting is irrelevant. Consider a qualified CPU route if host memory permits. A new execution choice needs fresh review.

**Insufficient host memory.** Consider the decoded shape, float32 conversion, planned resampling, number of output classes, padded patches and CPU accumulation. Close unrelated studies. A small compressed file can expand substantially. Do not silently crop an image to evade the model’s required field of view.

**Insufficient disk space.** Locate the failing volume. The installation cache, preparation area, attempt directories, managed model staging and export destination may all use different disks. Free space outside active studies or choose a fresh writable destination. Retain ownership records, model folders, native validation evidence and the last usable attempt.

A package that loads on a small synthetic patch can still exceed available resources for the actual volume. Preserve the exact error and dimensions when requesting help.

[Locate the first failed step](aihelpstart.md) · [Recover a rejected training design](aihelpdata.md)
