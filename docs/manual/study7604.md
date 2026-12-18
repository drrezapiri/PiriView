# 76.4   Know what is stored on disk

Keep **Signal.piribatch** with its **Signal.piribatch.cases** storage tree and the original source images. Back them up together while the project is idle. Save a separate portable copy when relocating a study.

| Operation | Persistence and risk |
|---|---|
| Add a case | Registers original image identities and references. The checkpoint stores workspace state and mask data. This does not make an independent image archive. |
| Edit a disk mask | Does not refresh the checkpoint. Import a reviewed revision explicitly. |
| Save changed work | Appends a checkpoint. Changing display names does not turn the original into a new source. |
| Move an image | May break source resolution. Restore its exact bytes and path, or use verified source recovery when offered. |
| Publish a version | Copies the chosen content and required dependencies into portable storage. Preserve that entire folder. |
| Export tables | Creates a separate record of selected results. It cannot restore image files or the live project. |

Each saved case has a case ID. Each checkpoint has a file ID and digest. Keep original DICOM instances together. An image of identical shape with changed bytes is a different input. A renamed case cannot repair a broken file reference.

[Checkpoints](study8001.md) · [Recover missing files](study9403.md)
