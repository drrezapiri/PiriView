# Contributing to PiriView

Start with the research task that is affected. A small, reproducible example helps reviewers check image geometry, numerical results and compatibility with saved work.

**Keep sensitive information private.** Never submit patient data, identifiable screenshots, credentials or sensitive project files. Exclude institutional details, medical images, authentication tokens, private paths, model weights, raw logs and diagnostic archives. Use [synthetic practice data](docs/README.md#practice-files). Check headers, pixels, filenames, worksheet properties and each frame of any recording.

For vulnerabilities use **GitHub private vulnerability reporting** when enabled. Follow [SECURITY.md](SECURITY.md) and keep details out of issues, discussions and pull requests.

## Choose a contribution

- **Bug report.** When Issues is available, choose the bug template. Include the build, platform, installation method, exact synthetic steps and expected and actual results. Describe units and geometry when reporting a calculation.
- **Feature request.** Describe the research question, current workaround, proposed interaction and a result that a reviewer can check. Explain effects on existing projects.
- **Documentation.** Identify the chapter or screen, version and ambiguous step. Suggest corrected wording with a synthetic example.

## Prepare a focused change

Follow [source installation](docs/INSTALLATION.md) to create a fresh environment. From the project root, install the development dependencies. The following Windows example exercises the packaging tests. Choose tests for the behavior you change.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,three_d]"
.\.venv\Scripts\python.exe -m pytest -q tests/test_distribution_records.py
```

1. Work on a separate branch. Read the [source map](docs/ARCHITECTURE.md). Follow nearby naming, types and module boundaries. Keep numerical operations separate from Qt controls. Avoid unrelated formatting changes.
2. Add a focused regression test using synthetic inputs. Preserve physical coordinates, units, label identity, project authorization and existing saved workflows. Explain any compatibility change, including recovery from a failed operation.
3. For headless Qt checks set `QT_QPA_PLATFORM=offscreen` in the test shell. Also check interactive changes on a real desktop, including scaling where relevant. Identify unavailable devices and skipped tests.
4. Update the [canonical guide](docs/USER_GUIDE.md), [FAQ](FAQ.md) and affected examples. Follow [manual conventions](tools/manual/README.md). Check links, captions and reader resources. Keep personal data, build products, caches and configuration out of commits.
5. For packaging changes, build a wheel with `python -m pip wheel --no-deps . -w dist`. Install it in a separate clean environment with matching dependencies. Verify Help, artwork, workers, local launch and a synthetic project round trip outside the checkout.

## Submit for review

Explain the motivation, affected workflows, commands run, results and remaining uncertainty. Review the diff for sensitive material. Include only work you are entitled to contribute under [GPL-3.0-only](LICENSE) or compatible third-party terms. Identify adapted material, upstream version, authors, license, modifications and required notices. Preserve existing credits and report dependency changes in [third-party notices](THIRD_PARTY_NOTICES.md).

For broader checks, the suite supports `python -m pytest` and `python tools/ci_tests.py --ci-shard 0/8` through `7/8`. External nnU-Net integration tests require a compatible isolated interpreter in `PIRIVIEW_TEST_NNUNET_PYTHON`. Large-volume tests need additional RAM and disk space.
