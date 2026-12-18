# 144.1   Import an intact PiriView package

**Tutorial 18 · Bring a trusted model into a new profile.** Obtain the original complete package from an authorized collaborator, its version, expected digest, license, input assumptions and documentation. No weights are in the tutorial ZIP.

1. If transport used compression, extract the package to a normal folder. Locate **model.json** and the relative files it names. Select the containing directory, not the JSON file, ZIP, parent collection or an individual fold.
2. Choose **AI Models → Import folder…**. A native manifest selects the native importer. Read the inspection summary including required managed space, metadata and warnings. Resolve unexpected differences with the provider.
3. Confirm the managed copy only when satisfied. Review **Integrity** and **Runtime** for that version. Verify and enable the intended version as applicable. Keep the external package until you have a separate backup.

An unresolved package draft may document a component without supporting inference. A failed native import is not permission to remove model.json and guess a different format. Obtain the correct manifest and matching artifacts. Raw framework results use the separate discovery route on the next page.

[Separate integrity, loading and research use](aidetail.md) · [Recognize an external result directory](aiimporttree.md)
