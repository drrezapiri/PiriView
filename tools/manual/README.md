# Maintaining the illustrated manual

The reader, PDF and FAQ use the same UTF-8 Markdown. Start in `docs/catalogue.json`. Its ordered topic keys are the permanent routes, even when titles or section numbers change. The file maps prerequisites, related pages, search keywords, figures, questions and functionality to those routes. The reader groups by the visible group name. The existing guide and root FAQ are entry points. Add a link to each new page in the guide.

## Verification for documentation-only changes

For the Batch and later chapters, verify the documentation being delivered. Use only the relevant exercises below. Reuse unchanged examples and approved captures.

- Follow the tutorial steps on synthetic data. Check the control names, expected outputs, units, calculations and missing values.
- Match screenshots and captions to the steps. Check that controls are legible and that no private information is visible.
- Inspect the cumulative PDF for A4 portrait pages, readable figures, tables and equations, consistent margins and working bookmarks and hyperlinks.
- Check affected offline Help topics, search results, figures, FAQ links and navigation. If packaging changes, check that packaged Help contains the same resources.

Report discrepancies using a minimal synthetic example. Keep the report separate from the illustrated exercise. See [Contributing](../../CONTRIBUTING.md) and [Security and privacy](../../SECURITY.md).

## Work through a section

1. Run `python tools/manual/check.py --pending` from the repository root. Filter by the prefix in `sections.json`. The two tab-separated indexes contain stable IDs and short labels for features and candidate questions. Do not recalculate keys when moving a section. Add newly discovered controls once. Keep aliases for superseded entries when splitting a topic.
2. Write one focused section per file under `docs/manual` or `docs/reference`. Use a single level-one title matching the catalogue. Give the reader an access route, prerequisites, inputs, controls, a worked example, an expected result, failure recovery and persistence limits. Use exact UI labels. Verify the operation in a disposable session. Add approved answers under a category in root `FAQ.md`, using level-three headings and relative links. Retain the question ID when editing wording.
3. Use paragraphs separated by blank lines, numbered steps, simple lists, tables of two to six columns, bold emphasis, inline code and single-line quoted tips. Use relative file links. Record each numbered figure as a Markdown image with the entire caption as alt text. The filename stem is the stable figure key. Reuse an existing task key where appropriate. Include new keys, prerequisites, verification method and writing status in the catalogue. A mapped feature means the page discusses it. Completeness still requires individual review.
4. Check the rendered reader in both themes and at 100% and 150% scaling. Inspect the PDF. When checking packaged Help, open the reader outside the checkout. The PDF uses a page for each section and FAQ category and refuses overflowing content. Split longer sections and extend contents pagination as needed. Review the title, imprint, captions, document edition, navigation and disclosure after changes.

## Reproduce the examples

Use a disposable development environment with the application and its development dependencies. Run these commands from the repository root with an empty output directory outside the source.

```sh
python tools/manual/segmentation_case.py ../PiriView_Tutorial_Dataset.zip
python tools/manual/capture.py ../captures
python tools/manual/viewer.py ../viewer-captures
python tools/manual/figures.py ../viewer-captures ../review-figures --viewer
python tools/manual/figures.py ../captures ../review-figures
python tools/manual/check.py
python -m pytest tests/test_manual_help.py
```

The example generator needs NumPy, nibabel and pydicom 3 (reference build 3.0.2). It writes a new ZIP and refuses to replace an existing one. The exercise creates the same synthetic case in temporary storage, verifies the rejected and accepted geometries, drives Qt pointer events, checks actual values, saves, reloads and moves only a synthetic file. It sets an in-memory local identity. File choices and text and colour input are scripted. No native file picker is captured.

For the reference captures use PySide6 6.11.2, Linux with DejaVu Sans, the Qt offscreen platform, 100% scale and the dark theme. Set `QT_QPA_PLATFORM=offscreen` before launch. The main canvas is 1360 × 900. Screenshots of individual panels use their natural size. The temporary example path is disposable. Inspect every pixel and overlay for private information, dangling callouts and changed measurements. Check the figure crops at full size before copying approved PNGs into `docs/assets/manual`. Do not include raw working folders or the tutorial volumes in the package.

For Windows-specific pictures, use existing approved captures. Check the captions against the depicted version and exclude usernames, local paths and unrelated items. Keep unavailable screens out of the manual.

## Segmentation and Statistics

The extended generator calls the original dataset generator unchanged. Compare the extracted members with the earlier archive. Use a disposable application profile and the same offscreen settings as above. Capture at 1360 × 1100. Run sequentially because the import screenshot is common to several exercises.

```sh
for scene in manual threshold contours elements post masking exchange stats compare_volumes
do
    python tools/manual/regions.py ../regions "$scene"
done
python tools/manual/figures.py ../regions ../region-figures --regions
```

Check the proposed and accepted counts, mask exclusions, project reloads and the full NIfTI array and affine assertions. The script drives the application with temporary synthetic inputs. Compare morphology independently with a sampled 2 mm ball, face connectivity and a zero-padded Gaussian with sigma (2, 2, 1) in NIfTI array order, truncated at three standard deviations. The functional checks do not qualify a graphics driver or a clinical workflow.

## Scope of the control inventory

For the active Statistics workflow trace Open results to StatisticsResultsWindow. The earlier StatisticsHistoryDialog and HistogramEditor are still present in source. Their bin-width editor, Fit, Apply histogram, Reset preview, Keep previous versions, rename and removal confirmation controls are not entry points in this reader workflow. Do not mark the remaining inventory entries as live controls without verifying a route. The current row controls combine recorded bins and change presentation only. The tab close button removes that retained run.

## Capture 3D views and films

Use the full three_d extra on a qualifying Linux graphics host, this source tree installed in the active environment and a fresh disposable profile. Keep the rendering checks enabled. Use a new directory outside the checkout with a raw subdirectory. System ffmpeg and ffprobe are needed for independent decoding. Use the same Qt capture scale and fonts as above. The separate detached control widgets have their normal Qt application palette.

```sh
mkdir -p ../scenes/raw
python tools/manual/volume_case.py ../scenes/PiriView_Tutorial_Dataset.zip
python tools/manual/volume_capture.py ../scenes
python tools/manual/volume_render.py ../scenes --all --films
python tools/manual/volume_verify.py ../scenes
python tools/manual/figures.py ../scenes/raw ../scenes/figures --volume
```

Stop on any failed command. The new generator includes the older cases. Run it instead of the earlier ZIP commands for a cumulative archive. Compare all prior members byte for byte. The example uses original imports, reviewed fusion, masked-volume publication, threshold generation and package processing through PiriView application services. It checks both native snapshots. The Lab replay uses the ordinary Qt postprocessing actions.

PatientScene, its orientation marker, screenshot writer and rotation exporter produce the actual graphics. The camera script uses the renderer’s fit directions and zoom. The gesture check sends events through the production interactor. Qt panels are captured separately. No independent scene renderer or substitute animation is used. Control crops, views and decoded film strips are arranged in reading order. Production code has no dependency on these tools.

Review each image before copying the z- figures into docs/assets/manual. The 43 new figures use 69 distinct application captures (70 panels with two separate crops of the main window) and 18 decoded frames. Inspect all six clips for motion and visible subjects independently of the stream checks. A headless run cannot validate the combined desktop window, operating-system dialogs, native pointer handling or Windows graphics.

## Reproduce the vascular laboratory

Use the same temporary local profile and Qt offscreen environment. Run in Bash with an empty output folder. The vascular generator includes all previous exercises. Keep the earlier scripts beside it. Use the same Python, NumPy, nibabel, SciPy, pydicom and compression versions for byte comparisons. The generator produces patient-free NIfTI files, RAS affines, LPS route tables, geometric checks and hashes. The analytic lengths use quadrature separately from the rendered chord approximations.

```sh
set -eu
mkdir -p ../arteries/raw
python tools/manual/vessel_case.py ../arteries/PiriView_Tutorial_Dataset.zip
for name in Straight Curve Tortuous Focal Aorta
do
    python tools/manual/vessel_capture.py ../arteries "$name" manual
done
for mode in ct mask gap guide paint
do
    python tools/manual/vessel_capture.py ../arteries Focal "$mode"
done
for name in Curve Tortuous Long
do
    python tools/manual/vessel_capture.py ../arteries "$name" study
done
for name in Oblique Focal Aorta
do
    python tools/manual/vessel_capture.py ../arteries "$name" exp
done
for name in Tortuous Focal
do
    python tools/manual/vessel_capture.py ../arteries "$name" extra
done
python tools/manual/vessel_capture.py ../arteries Aorta render
python tools/manual/figures.py ../arteries/raw ../arteries/review --vessels
python -m pytest tests/test_manual_help.py::test_vascular_reference_geometry_and_complete_archive
```

The manual, repair and tracking workflows use real Ctrl gestures at target positions. Comparative frames use exact patient coordinates entered through the annotation service to avoid rounding anchors to the display. The harness sets some positions and FOV values directly, including 14, 18, 22, 24, 100 and 170 mm. UI magnifiers advance by ratios. The numerical results come from settled PiriView frames, interactive ruler drags, mask contour conversion and profile samples. Inspect all panels alongside their captions before updating the v- assets. Reuse a source capture only once in the screenshot count. The scripted tests check the source archive, independent geometry, masks and oblique cell intersection. See chapter 50 for the independent calculations.

## Build the PDF

Use Python 3.11 or 3.12 with ReportLab 4.4.10 and the regular and bold DejaVu Sans TrueType fonts. Set `MANUAL_FONTS` to their folder if it differs from the Linux default. These are authoring dependencies only.

```sh
python tools/manual/pdf.py ../manual.pdf
```

The document version comes from the catalogue. The application version comes from package metadata. The advanced section comes from the opening of `docs/INSTALLATION.md` and the research statement from `DISCLAIMER.md`. The print layout preserves internal links, and identifies specialist pages available only through the reader. Keep the generated PDF and ZIP outside version control.

## Lung Perfusion

Use a fresh disposable profile on the Linux offscreen host described above. Keep the existing generators together. Use a new directory and run from the repository root with the application importable. Render requires the 3D dependencies and a working desktop OpenGL 3.2 or newer context. Pass --films to Render for a separate short rotation check.

```sh
set -e
mkdir -p ../pulmonary/raw
python tools/manual/lung_case.py ../pulmonary/tutorial.zip
python -m zipfile -e ../pulmonary/tutorial.zip ../pulmonary/kit
(cd ../pulmonary/kit && sha256sum -c SHA256SUMS_LUNG)
for study in Signal Points Manual Offset Expected Shift Crop Coarse Partial Repair Right Left Sweep Tenfold Ops Tiny Later Stats Stage
do
    python tools/manual/lung_capture.py ../pulmonary "$study"
done
python tools/manual/lung_capture.py ../pulmonary Render --films
python tools/manual/figures.py ../pulmonary/raw ../pulmonary/review --lungs
python tools/manual/check.py --pending
```

The harness sets choices on real Qt controls, uses the import and reviewed fusion services, loads the accepted pair, drives generation and package jobs, and compares native arrays and NIfTI round trips. It uses a temporary library. Capture each study in its own process. Source review and regression tests also cover independent selection and error handling. The point example uses physical coordinates. The reopen check restores a project in a new window. Native file pickers and desktop driver support require separate verification.

Compare the l- figures with the original views before copying approved assets. The two charts are drawn from Checks.json. Count distinct application captures once even if two figures use different crops. For matched comparisons use the same physical station and windows. Tiny shows the off-centre island at S = 20 mm. The independent generator uses NumPy and SciPy on arrays in file axis order. Its coarse case interpolates validity separately from values. It has no application imports.

## Reproduce the Batch Workspace studies

Chapters 75–101 use Batch/Cases. The original twelve-case generator is stored as cohort_case.py and ships in the tutorial ZIP as batch_case.py. Its independent reference uses NumPy, nibabel and SciPy. The seven saved study exports under Batch/Examples supply the native workbook, CSV and interruption examples. Point EXAMPLES at this directory in a previously extracted Batch tutorial. Preserve the recorded files to retain the run IDs and times. The c- figures are the original embedded Batch illustrations recovered losslessly from the earlier manual. Keep the teaching diagrams separate from counts of interface captures.

Chapters 102–124 use Blocks. The source batch_case.py bundles both studies and ships as block_case.py. To rebuild directly from the extracted kit run `python block_case.py ../practice.zip`. SHA256SUMS_DOC08 covers the combined kit. SHA256SUMS_BATCH covers the original twelve-case edition. Each earlier list still covers its own subset.

Use the same offscreen Qt setup as the other captures. Start in the repository root with the application and its research dependencies installed. Use a fresh directory outside the checkout for each replay. The tutorial is cumulative. Its generator calls the earlier generators and does not import the application.

```sh
set -eu
mkdir ../batch-study
export PYTHONPATH="$PWD/src:$PWD/tools/manual"
export QT_QPA_PLATFORM=offscreen
export QT_SCALE_FACTOR=1
python tools/manual/batch_case.py ../batch-study/batch-kit.zip "$EXAMPLES"
python -m zipfile -e ../batch-study/batch-kit.zip ../batch-study/kit
(cd ../batch-study/kit && sha256sum -c SHA256SUMS_DOC08)
python tools/manual/batch_capture.py ../batch-study/raw
python tools/manual/batch_figures.py ../batch-study/raw ../batch-study/figures
python tools/manual/check.py --pending
python tools/manual/pdf.py ../batch-study/manual.pdf
python -m pytest -q tests/test_manual_help.py
```

The exercise uses three paired label maps on scalar ramps. The additional Channels study uses a simulated CT reference and a scalar overlay. The independent key enumerates exposed faces on these interior shapes and uses Euclidean distances between all pairs of face centres. It uses no application metric code. The capture checks stored results, configured workbooks, CSV packages, source interruption, saved-revision changes, Dataset version membership and a local handout return. It prints the number of retained cohort snapshots before and after a portable transfer. Recheck that behaviour against the transfer guidance when the managed file list changes.

The harness supplies the input choices to real Qt widgets and calls the corresponding application services. It uses disposable files, local synthetic identities and no online authentication, external invitations or model execution. The prediction illustrations show setup controls only. Native operating-system pickers are outside this exercise. CSV extracts in the new directory are for numerical verification. Do not copy the work area into the manual.

Inspect the full captures and lossless excerpts before replacing the b- images under docs/assets/manual. The bounds in batch_figures.py refer to the 100% capture. It stacks two wide label tables in column order. Multiple crops from one source count as one application capture. Timestamps, identifiers and hashes in the interface vary between runs. Keep those from the same replay together. For a refreshed PDF, check the page dimensions, rotation, footers, outline destinations, clickable figure details and chapter links against the actual generated file.

## Separate checks for Windows and graphics

The following checks belong to comprehensive application validation. Keep them separate from documentation delivery.

For new Windows setup illustrations, use an approved build in a fresh standard account with a neutral folder and no other work visible. At 100% and 150% scaling capture the wizard name and directory page, optional shortcut choice, Start group, About, diagnostics result and Installed apps entry before removal. Capture only the active window or relevant control. Check captions and shortcut targets against the installed version.

For graphics and vascular validation, use the corresponding working directories described above. Run the interactive diagnostic on the actual desktop before drawing conclusions about its driver.

```sh
python -m piriview.three_d.diagnostic --check --output ../scenes/diag
python -m piriview.three_d.diagnostic --check --output ../arteries/graphics
python -m pytest -o addopts="" tests/*vasc*.py tests/test_manual_help.py tests/test_help.py
```

## AI chapters 125–156

Build the cumulative tutorial kit from the delivered Batch tutorial ZIP. The generator copies its members and adds AI/START.txt, 60 synthetic image and reference pairs with sidecars, a subject assignment table and unresolved schema examples under AI/Design. It needs NumPy and nibabel. The extracted ai_case.py can also rebuild from a Batch tutorial ZIP if its AI/Design directory remains alongside it. Give the output a new name.

```sh
python tools/manual/ai_case.py ../batch-study/batch-kit.zip ../previous-kit.zip
python -m zipfile -e ../previous-kit.zip ../ai-kit
```

For the AI illustrations use the offscreen setup described above with a disposable profile. Put src and tools/manual on PYTHONPATH. The first call photographs a genuine repeated-mask warning with the older simulation. The second uses separate synthetic masks for each development subject. The remaining call prepares lossless details, diagrams and a synthetic transformation illustration with Pillow and SciPy. It also uses existing segmentation and comparison figures as the sources of four enlarged details.

```sh
python tools/manual/ai_capture.py ../ai-kit ../ai-raw study repeat
python tools/manual/ai_capture.py ../ai-kit ../ai-raw engine design study
python tools/manual/ai_figures.py ../ai-raw ../ai-figures
python tools/manual/pdf.py ../ai-edition.pdf
```

Only named illustrations in docs/catalogue.json belong in docs/assets/manual. Keep the rest of the capture directory outside the checkout. The workflow form uses an in-memory definition with unresolved teaching references. The recipe editor uses teaching labels. Neither represents completed work from an engine. The run and deployment screens deliberately show pending states. The scripts do not install a framework, register weights or train a network.

The same Markdown, root FAQ, figure names and catalogue supply the PDF and the existing packaged Help resource patterns. The AI tutorial indexes, glossary and controls are under docs/reference. The design files belong to the separate exercise kit. They are never presented as installed packages.


## Cumulative edition

Run these production commands from the repository root with the documented PDF dependencies and fonts. Supply the 443 cumulative synthetic files as `previous-kit.zip`. When starting from the 448-file distribution, make a separate input copy omitting only the five top-level entries `00-Start.html`, `LICENSE`, `Tutorials.txt`, `DejaVu.txt` and `XlsxWriter.txt`. The generator adds these five entries once. Preserve all exercise folders and their checksum lists. Choose a new output directory.

```sh
python tools/manual/pdf.py ../PiriView_User_Manual.pdf
python tools/manual/kit.py ../previous-kit.zip ../PiriView_Tutorial_Dataset.zip
```

`docs/catalogue.json` defines the thematic parts in reading order. Include a topic key in its part and keep each chapter together. The FAQ part draws its categories from the root FAQ. `faqSections` starts a new bookmark group at the indicated category heading. The PDF generator derives local contents, page numbers, chapter destinations and return links from this order. A table link in an `index` topic receives its printed page reference during composition. Use ordinary relative links in Markdown so the offline reader can follow them too.

Edit the guide and the corresponding Markdown topics together. The tutorial directory in `lessons.py` groups a continuation with its original exercise. The short Blocks study is one connected example. The archive guide is built from `kit.md`, `kitmore.md` and `kitbuild.md` in `docs/reference`. Keep earlier data and their subset checksum lists together.

For the three Preferences figures, use `preferences_capture.py` with a new output directory and the application source on PYTHONPATH. It opens the application dialog with in-memory defaults. The documentation resources use the same filename stems as the captures. Keep temporary screenshots and generated deliverables outside the source tree.
