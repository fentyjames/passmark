# Labs Cloud Workspace — Phase 1 Design

**Date:** 2026-06-10
**Source spec:** `PASSMARK_JupyterLab_Cloud_Workspace_Master_Specification.md` (v1.0)
**Route:** `/labs/` · **API:** `/api/v1/labs/`
**Decisions confirmed by user:** new `apps/labs` Django app; Pyodide in-browser execution engine.

## 1. Context and audit findings

The master spec describes a multi-year platform (JupyterHub, code-server, Docker/K8s,
MinIO, MLflow, Spark, GPU pools, auto-grading, real-time collaboration). The codebase
already contains a partial implementation:

- `/labs/` serves `templates/jupyter/index.html` — a single-textarea editor.
- Backend `jupyter/api/jupyter_integration/` was a transplant from an external
  healthcare project: medical dataset categories, `'patient'` default role, imported
  via a `sys.path.insert` hack in `config/settings/base.py`.
  *(Update 2026-06-11: the transplant code — `jupyter/api/`, `jupyter/frontend/`,
  `jupyter/sandbox_service/` — has been deleted; `jupyter/` now contains only the
  PassMark Phase 2 hub stack.)*
- Code execution proxied to a Docker sandbox-service + JupyterHub stack
  (`jupyter/jupyterhub/docker-compose.yml`) that is not running — Run always failed.

## 2. Phasing the master spec

| Phase | Scope | Infrastructure |
|---|---|---|
| **1 (this design)** | Multi-cell notebooks, in-browser Python (Pyodide), smart package auto-install (micropip), environment presets, dataset library + upload, notebook templates, offline-capable execution | None — runs on the existing Django dev server |
| 2 | JupyterHub (server kernels), code-server at `/labs/vscode/`, tensorflow/pytorch | **Built 2026-06-11** — deploy-ready stack in `jupyter/jupyterhub/`, guide in `jupyter/PHASE2_DEPLOYMENT.md`; Django integration live (`/api/v1/labs/hub/*`, `/labs/vscode/`); awaits a Docker host. The old sandbox-service was dropped (Pyodide replaced it). |
| 3 | MinIO storage, MLflow experiment tracking, model registry, auto-grading, collaboration | Dedicated deployment |
| 4 | Spark/Dask big data, GPU pools, multi-tenancy/SSO | Cluster |

Phase 1 deliberately fulfills the spec's stated differentiator — **offline-first
execution** — because Pyodide (CPython compiled to WebAssembly) runs entirely in the
browser and is cacheable. Server-side kernels can never be offline-first.

## 3. Architecture

### Backend — new `apps/labs`

Replaces `jupyter_integration` (removed from `INSTALLED_APPS`, URL include and
`sys.path` hack deleted; the `jupyter/` folder stays on disk as the Phase 2 Docker
reference). Models (UUID PKs, owner-scoped):

- **Notebook** — `title`, `description`, `content` (JSON: `{cells: [{id, type:
  code|markdown, source}], environment}`), `language` (python only in Phase 1),
  `environment` (preset key), `visibility` (private/public), `tags`,
  `execution_count`, `last_run_at`, timestamps.
- **LabDataset** — `name`, `description`, `file` (`media/labs/datasets/%Y/%m/`),
  `format` (csv/json/xlsx/txt/sqlite/image/other), `file_size`, `is_public`,
  `course` (optional FK to `courses.Course`), `download_count`, `owner`.
  Education categories replace the medical ones.
- **NotebookTemplate** — `name`, `description`, `category`, `content` (same JSON
  shape), `environment`, `difficulty`, `is_active`, `order`. Seeded with 4 starters
  via data migration (Python basics, pandas analysis, matplotlib charts,
  scikit-learn ML).

API (`/api/v1/labs/`, DRF router):

- `notebooks/` — CRUD, owner-scoped queryset (+ public read), `fork` action,
  `run` action (increments `execution_count`, sets `last_run_at` — client-side
  execution telemetry, no code crosses the wire).
- `datasets/` — list (public + own + course-enrolled), create/destroy limited to
  teacher/admin roles; multipart upload; `file_size` set server-side.
- `templates/` — read-only list + `use` action (creates a Notebook from template).

### Frontend — `templates/labs/index.html`

Colab-style workspace, same Alpine/HTMX/Tailwind stack and DESIGN_SYSTEM tokens:

- **Layout:** left rail (My notebooks / Templates / Datasets tabs) + main notebook
  pane with cell list; mobile collapses rail to a drawer-style toggle.
- **Cells:** code and markdown; add/delete/move; per-cell output area; Shift+Enter
  runs; Run-all button. Markdown rendered with `marked` (CDN) into prose styling.
- **Kernel:** Pyodide v0.26 from jsDelivr, lazy-loaded on first run. Status chip:
  *starting → ready / unavailable*. stdout/stderr captured via `setStdout/setStderr`;
  last-expression repr echoed like Jupyter; tracebacks rendered red.
- **Plots:** matplotlib forced to AGG; after each run, open figures are serialized to
  PNG and shown as `<img>` outputs.
- **Smart dependency manager (spec §Automatic Package Installation):** on
  `ModuleNotFoundError`, auto-`micropip.install(<pkg>)` with an inline "Installing
  pandas…" notice, then re-run the cell once.
- **Environment presets:** Data Science / Machine Learning / NLP-lite / Plain Python —
  package bundles preloaded via `pyodide.loadPackage`/micropip on selection
  (limited to Pyodide-compatible wheels; tensorflow/pytorch deferred to Phase 2).
- **Datasets:** list with size/format; "Open in notebook" fetches the file and writes
  it into the Pyodide FS at `/data/<name>` so `pd.read_csv('/data/x.csv')` works;
  teachers/admins get an upload form.
- **Trust/status row:** kernel state, packages loaded count, session timer,
  offline-capable note — consistent with the v2.1 premium layer.

### Security

No user code ever executes on the server in Phase 1 — execution is fully client-side
in the browser's WASM sandbox, which eliminates the server-side RCE surface the old
`execute` endpoint would have had without its Docker sandbox. Uploads are
size-limited (25 MB) and extension-checked.

## 4. Out of scope (Phase 1)

R/Julia kernels, VS Code, terminals, git integration, collaboration, auto-grading,
MLflow/MinIO/Spark/GPU, SMS notifications, malware scanning, quotas. The old
`jupyter_integration` tables remain in the dev SQLite file but are unmanaged.

## 5. Verification

Playwright smoke: login → `/labs/` → create notebook → run `print(1+1)` cell →
assert output "2" and zero console errors; `ui_verify.py` regression suite stays green.
