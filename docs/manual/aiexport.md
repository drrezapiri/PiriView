# 145.3   Save trained weights for inference

**Tutorial 25 · Export a trained model.** Start in **AI Experiment → Models** with a completed compatible fit, reviewed [registry](aicard.md) and selected folds. No trained output is needed to study the structure below.

1. Record the deployment strategy and exact selected fold IDs. Read **Details** for plans, channels, classes and postprocessing. Check metadata for identifiers and sharing rights.
2. Choose **Save Model…**. Select a new destination such as **Signal_v1.pirimodel**. Use a parent folder with sufficient free space for staged copies. An existing destination is refused.
3. Allow copying to finish or cancel before publication. Retain the completed folder as one unit. Saving alone does not install it. For local use choose **Add to AI Models** separately.

A .pirimodel is a directory. Expect model.json, plans.json and dataset.json together with one fold_N/checkpoint_final.pth for each chosen local fold. Common metadata is stored once. The manifest includes validation and training evidence, deployment choices and artifact checksums. Original training images, source masks, caches and logs are outside this export. Metadata, paths, class names or information in the weights can still be sensitive.

If the program reports missing evidence, return to the exact attempt. Do not substitute another checkpoint. For continued training keep the [experiment archive](aicontinue.md).

[Review declarations before packaging](aibuildjson.md) · [Move from a CUDA host to CPU](aitransfer.md)
