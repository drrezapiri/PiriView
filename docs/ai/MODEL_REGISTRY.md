# AI model registry

The active profile owns a local registry. It contains only models you add. Treat imported checkpoints as executable content. Read [model import](../EXTERNAL_NNUNET_IMPORT.md) before qualification.

## Visible registry sections

Models → **Complete registry** opens fourteen individually collapsible sections.
Technical fields are visibly populated and read-only. Editable semantic fields are
labelled required (*) or optional. Name is suggested from the experiment. Version
starts at `1.0.0`. Neither intended use nor clinical populations/authors are guessed.
The minimum required values for Save Model and Add to AI Models are name, version,
authors and intended use. Unknown technical values are null/absent, not fabricated.

| Section | Automatically populated | User entered / reviewed |
| --- | --- | --- |
| Identity | Stable model/package ID derived from name. Source type. Draft creation and finalization UTC dates | Suggested name/version. Description |
| Authors / ownership | Trusted existing information only. None invented | Authors. Institution. Contact/corresponding information |
| Intended use | No inferred clinical claims | Intended use. Intended population. Setting/context. Limitations. Separate inclusion/exclusion criteria. Legacy combined inclusion/exclusion. Notes |
| Training population | Unique training-case union of completed folds. Per-fold train/validation counts. Recorded numeric/categorical/boolean case-field summaries with units, available count, numeric range/mean or category counts | Independent training-population description |
| Dataset provenance | ID. name. Revision. Content/manifest SHA-256. Case count. Portable Dataset ID/schema/manifest. Selected inputs/targets and case-field roles | None |
| Task and typed I/O | TaskSignature. Actual component input/output PortSpec records. Channels. Labels. Output geometry/coverage | None |
| Engine/backend | Logical engine ID (`local_nnunet`). display name. Backend/framework/version. Known runtime versions. Model ID/name. Required inference capability | None |
| Preprocessing | Representation identity/revision. Authoritative recipe. Engine/backend/version. Full plans/Dataset metadata. Spacing, normalization and resampling where recorded | None |
| Training | Saved overrides excluding host output/cache paths. Trainer. Architecture. Effective batch size where known and Automatic/Override mode. Requested device. Recorded actual devices. Epochs/run evidence. Partition strategy/assignments/seed. Planned/trained folds. Saved augmentation choice | None |
| Validation | Every experiment fold's state, foreground and per-class metrics. Completed/planned counts. Metric names. Equal-fold mean/population SD and count. Coverage. Unique cases with available validation metrics | None |
| Deployment | Engine-supported strategy. Exact selected folds. Inference settings. Ensemble semantics | Select all planned completed folds, an explicit completed subset, or one completed fold |
| Artifacts/checksums | Required files, relative paths, roles, exact sizes and SHA-256. Total bytes. Model artifact fingerprint. Package contents | None |
| Software/reproducibility | PiriView and engine versions. Known framework versions. Per-fold captured runtime/Python/device/timestamp evidence | None |
| License/source | Known trusted information only | License. Source/reference/DOI/URL |

Dataset population descriptions, sites, scanners, vendors and demographics are not
inferred from filenames/channel labels. Recorded structured case fields can supply
population summaries. Unsupported free-text values are not copied into summaries.
The current portable Dataset does not always carry site/scanner/modality or Python
version evidence. Such information remains unknown. New TRAIN launches save bounded
logical runtime evidence in their owned attempt. Old runs remain usable without it.
Epochs and requested settings remain distinct from recorded completed-run evidence.

## Shared package schema

- Package identity: `package_id`, `model_version`, `display_name`.
- `publisher_card`: authors, organization, intended use, license/references/status.
  optional semantic details include description, populations, setting, contact,
  limitations, inclusion/exclusion and notes.
- `components[].inputs/outputs`: ordered typed ports. Image, segmentation/labelmap,
  category, continuous/scalar and boolean (category `false`/`true`, boolean definition)
  ports, including multiple inputs/outputs, remain representable. Provider capabilities
  determine executability. The current nnU-Net adapter still takes one scalar image.
- `components[].adapter`: engine-owned backend/API/framework and inference settings.
- `components[].artifacts`: relative paths, role, byte count and SHA-256.
- `org.piriview.model`: `source_type`, logical `engine`, `deployment`, origin
  experiment/configuration IDs, `identity`, `training_population`, `dataset`, `task`,
  `typed_io`, `preprocessing`, `training`, `validation`, `artifacts`, `software`.

Structured section types and explicit unique deployment fold IDs are validated.
Registry artifact summaries/fingerprints must match canonical component artifacts.
The model fingerprint hashes artifact declarations. The package fingerprint is the
canonical manifest digest used by saved/installation receipts and AI Models Details.
it is not recursively embedded in its own manifest.

## Results and engine-owned deployment

Results remains independent of deployment selection. Local nnU-Net reads only each
owned attempt's `validation/summary.json`, checks saved validation-case membership,
and treats NaN/Infinity as unavailable. Comparable completed-fold metrics use equal
fold weighting and population SD (`ddof=0`). Partial K-fold coverage is explicit.
Custom repeated/partial validation is not pooled out-of-fold performance. All
experiment results enter registry validation. Deployment records its exact subset.

Local nnU-Net supplies three choices:

1. **All planned folds — Recommended**: requires every planned
   fold to be Completed with valid compatible artifacts. Default when the full plan
   is complete. An incomplete plan cannot finalize as a full ensemble.
2. **Selected completed folds · Explicit subset**: user explicitly chooses one or
   more completed folds. This is labelled a subset, including on an incomplete plan.
3. **One selected completed fold**: explicit one-fold deployment.

The provider checks every selected final checkpoint and ownership/hash evidence,
requires matching training plans/Dataset metadata, and packages common plans and
Dataset files once plus one separate checkpoint per selected fold. Missing/stale/
incompatible, Pending, Failed, Cancelled and Interrupted folds cannot finalize.

The fixed inference worker stages and verifies each checkpoint independently.
checks trainer/configuration/fold/plans/Dataset/mirroring axes and strict weights.
qualifies every selected fold's synthetic forward. And supplies separate parameter
sets to nnU-Net's stock `manual_initialization`. Multi-fold prediction calls
`predict_logits_from_preprocessed_data`, which averages fold logits. It does not
average weights, autodetect folds or dispatch manifest commands. Preprocessing and
native-grid restoration happen once per input. Prediction accumulation remains CPU.
The existing owned process, exact-byte trust and runtime/device qualification stay
in force. Workflow reviews use the full declared artifact count.

Upstream behavior is pinned to [nnU-Net 2.8.1 prediction source](https://github.com/MIC-DKFZ/nnUNet/blob/v2.8.1/nnunetv2/inference/predict_from_raw_data.py).

## Persistent draft and independent Save Model

`candidate.json` is an atomic experiment/configuration-owned draft, now schema 2,
with explicit migration from schema 1 preserving manual fields and fold selection.
It stores semantic fields, deployment choice, creation/finalization dates and optional
saved/registered receipts. Tab changes, close/reopen and legacy migration retain it.
Technical metadata is rebuilt from authoritative evidence and cannot be blanked by
editing semantic fields. Configuration changes retain a separate history/draft.

**Save Model…** asks for a new destination folder (suggested suffix `.pirimodel`).
That suffix names a folder containing the existing package format, not a new archive:

```text
model.json
plans.json
dataset.json
fold_0/checkpoint_final.pth
fold_1/checkpoint_final.pth
...only the selected folds...
```

The canonical manifest includes detailed registry, engine requirement, typed I/O,
preprocessing/inference configuration, exact deployment, complete validation summary,
training provenance and artifact checksums. No raw images, labels, logs, Python
executable identity or mutable experiment links are needed. Move the entire folder.

Export extends the existing `ModelPackageBuilder.export_folder` with explicit
artifact sources. It uses verified copies, checks space/size limits, stages privately,
checks the canonical package before publication, refuses existing destinations and
supports cancellation. It does not install an AI Models entry. Save-only also works
when the local catalogue is unavailable, using temporary inspection storage only.

## Add to AI Models and portability

**Add to AI Models** uses exactly the same finalized ModelPackage and registry schema.
Add-only copies required artifacts directly once into existing managed installation
staging, avoiding a second intermediate weight copy. After Save, registration reuses
the same saved manifest/artifact sources where their digest matches. The necessary
managed copy is independent of a removable/user-owned export. No hard links are used.

Saved and managed copies survive experiment deletion and do not silently mutate
on retraining. Duplicate authored name/version is rejected atomically. Choose another
version. Cancellation before publication leaves no installed model. The existing
folder importer can read this canonical package on another PC. no new external-model
onboarding workflow is added here.

After publication, an experiment-receipt write failure reports **Model saved. Receipt
not saved** or **Model registered. Receipt not saved**. The durable package/installation
remains available. A receipt failure does not masquerade as a failed artifact copy.

AI Models Details shows full registry/provenance and the logical engine requirement.
If the new machine lacks that engine, Details reports **Required engine: Local nnU-Net
(local_nnunet)** / **Status: Not installed** and points to **AI → AI Engines**.
Installation/verification and validation scores never substitute for explicit model
qualification or scientific validation. CPU inference remains available with a
qualified CPU engine. The originating computer's Python/CUDA paths are not identity.
