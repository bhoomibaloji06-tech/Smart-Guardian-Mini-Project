# Smart-Guardian-Mini-Project

Smart EV Charger Prototype — ESP32 IoT, FastAPI Backend, React Dashboard, and ML Predictive Fault Detection.

## Repository Structure

```text
Smart-Guardian-Mini-Project/
├── hardware/                  # ESP32 Arduino sketch (hardware/smart_guardian/)
├── backend/                   # FastAPI server, WebSocket bridge, SQLite models
├── ml/                        # Scikit-Learn training & inference scripts
├── frontend/                  # React + Tailwind CSS dashboard
├── API_CONTRACT.md            # Single source of truth for JSON & WebSocket payloads
├── .github/workflows/         # CI backup running pre-commit on every PR
├── .pre-commit-config.yaml    # Ruff, Prettier, clang-format, and Git conflict guards
├── .prettierrc.json           # Shared Prettier rules (frontend, docs, JSON/YAML)
├── .editorconfig              # Shared editor defaults (UTF-8, LF, indentation)
├── .gitattributes             # Enforces LF line endings across Windows & macOS
├── .clang-format              # Formatting rules for hardware/*.ino
└── pyproject.toml             # Ruff rules for backend/ & ml/
```

## One-Time Team Setup

Run once per laptop after cloning:

```bash
# macOS (recommended)
brew install pre-commit

# Windows / Linux (or inside a Python venv)
pip install pre-commit

# Enable Git commit hooks
pre-commit install
```

Check your repo against all hooks at any time:

```bash
pre-commit run --all-files
```

> Keep backend/ML packages inside a local `.venv/` (gitignored). Small trained `.joblib` models under 2 MB are allowed in Git; large weights (`.pt`, `.pth`, `.h5`, `.onnx`) and raw CSVs under `ml/data/` are gitignored.

## Branch & PR Workflow (Avoid Merge Conflicts)

1. Never commit directly to `main` (blocked locally by `no-commit-to-branch`).
2. Create a short-lived feature branch per task:
   ```bash
   git checkout main && git pull origin main
   git checkout -b feat/<stack>-<short-name>
   ```
3. Before opening a PR, sync with the latest `main`:
   ```bash
   git fetch origin && git merge origin/main
   ```
4. Keep changes inside your stack folder (`hardware/`, `backend/`, `ml/`, or `frontend/`). Update [`API_CONTRACT.md`](API_CONTRACT.md) in the same PR whenever any JSON field changes.
5. Open a PR into `main` and wait for **Repo Quality Checks** (`pre-commit`) to pass.

## Stack Guides

- **Shared API Contract:** [`API_CONTRACT.md`](API_CONTRACT.md)
- **ESP32 / Arduino IDE:** [`hardware/README.md`](hardware/README.md)
- **Backend:** [`backend/README.md`](backend/README.md)
- **ML:** [`ml/README.md`](ml/README.md)
- **Frontend:** [`frontend/README.md`](frontend/README.md)
