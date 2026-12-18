# Source map

The desktop entry point is `piriview.main`. It creates a Qt application and opens a local identity before constructing the viewer. Changing identity closes the current workspace and replaces its profile services.

| Directory under `src/piriview` | Responsibility |
|---|---|
| `core` | Shared models, physical geometry and immutable attribution |
| `ui` and `app` | PySide6 windows, palettes, controller and coordinated workflows |
| `imaging` and `segmentation` | Sources, import, image values, editable labels and masks |
| `app/statistics.py` and `quantification` | Region selection, metrics, comparisons and quantitative interpretation |
| `vascular` and `three_d` | Path reconstruction and isolated rendering, including rotation video |
| `project` and `batch` | Serialization, source resolution, case storage, project roles and assignments |
| `authentication` | Device identity, optional provider, session state and credential store |
| `ai` | Engines, registry, workflow and experiment services, worker entry points |

Keep coordinate conversions and quantitative policies testable without UI state. See [adding a source type](IMAGE_EXTENSIBILITY.md). Isolate long-running work from event handling. Workers must receive only the active profile's paths. Validate outputs against the original grid before adopting predictions. Keep the process boundary intact when packaging. Use [the test instructions](../CONTRIBUTING.md) to check source and installed builds.
