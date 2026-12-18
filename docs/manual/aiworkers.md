# 126.3   Read a worker request and its result

**Follow a prediction.** Select an eligible image and a package. PiriView prepares a description of the source and computation. Your review applies to those identities. Changing the image, runtime, device or component can invalidate that review.

1. The local service records a job and creates a per-job working area under ai/runtime/jobs. Inputs can include image arrays, configuration, file references and a model description.
2. A child process runs under the trusted interpreter. Request and result files, status records and captured output carry information between processes. Training also writes into the selected experiment workspace.
3. The desktop checks the returned data and current source identity before making a result available. A finished calculation and a saved segmentation are separate events.
4. Review the masks, accept intended outputs and save. Preserve the package version, settings, log and result identifiers independently of temporary storage.

**Storage practice.** Treat job folders, exports, preview files, model metadata, logs and intermediate arrays as potentially identifying. Temporary describes purpose, with no promise of immediate deletion after a crash. Never use a worker folder as your only research archive.

A second application instance can fail to acquire the runtime owner. Finish work in the first session and close it normally. Avoid deleting locks, moving active directories or changing profiles during a job.

[Find the records that belong together](aifiles.md) · [Open AI Engines and identify the controls](aiengines.md)
