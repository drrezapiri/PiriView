# 159.3   Know what returns after reopening

**Original images.** For a file-based intensity series the project records a source path, size and digest. For a DICOM series it can require every referenced instance. Relative paths can be retained when feasible. Moving a detached header without its data or changing a file under the old path can break restoration.

**Masks and derived images.** Committed segmentation data are embedded. Preserve the underlying images for alignment, intensities and display. A fusion depends on its sources. Keep [masked results and their validity](bundle.md) together with the original relationship. Save accepted predictions to retain the association and available provenance.

**Measurements and paths.** Retain committed annotations and recorded analyses in the project. Temporary strokes, active previews and Undo history are unsuitable as archives. For [vascular work](survival.md), check named paths, sections, smoothing and measurement associations rather than expecting the previously highlighted row.

**Perfusion.** The generated maps carry their recorded cutoff. On [reopening the example](lungproject.md) the live control returned to −5 although the classification used 20. Restore the intended value before generating another map. Keep a separate copy of the exact recipe.

**Experiment.** The viewer project is not the experiment collection. Preserve [Dataset companions](aistore.md), custom training output locations and the exported package separately.

[159.2   Create, duplicate and close a project](../manual/projectcopy.md) · [159.4   Move a study without losing its sources](../manual/relocate.md)
