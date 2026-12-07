# Colour lab

Run all commands from the repository root (the folder containing `app.py`).

Requires Python 3.10 or newer.

## Quick start

### Option A: pip + venv

macOS / Linux:

```bash
git clone git@github.com:fenkoli/alab_pro.git
cd alab_pro
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Windows PowerShell:

```powershell
git clone git@github.com:fenkoli/alab_pro.git
cd alab_pro
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

### Option B: uv

Install uv from <https://docs.astral.sh/uv/> if it is not already available.

```bash
git clone git@github.com:fenkoli/alab_pro.git
cd alab_pro
uv sync
uv run streamlit run app.py
```

`uv sync` creates a local `.venv` from `pyproject.toml` and `uv.lock`; the virtual environment is not stored in the repository.

### Run without hardware

Use the bundled simulation data and tick **Simulate hardware** in the sidebar.

Option A:

```bash
ALAB_DATA_DIR="$PWD/data/simulation" python -m streamlit run app.py
```

Windows PowerShell:

```powershell
$env:ALAB_DATA_DIR="$PWD/data/simulation"; python -m streamlit run app.py
```

Option B:

```bash
ALAB_DATA_DIR="$PWD/data/simulation" uv run streamlit run app.py
```

The simulation data includes a target and a few measurements, so the model is available immediately.

## Target measurement

For a real run, measure a new target before the optimisation loop:

1. Put the white calibration reference in place and calibrate the sensor.
2. Put the reference sample in the cuvette.
3. Click **Measure target** in the app, or answer yes in the terminal workflow.

The target is saved to `data/target.json` after the measurement. This file is generated at runtime and is not committed.

## Files

- `app.py` — Streamlit user interface, including the triangle plots and RGB colour swatches.
- `lab_session.py` — shared experiment workflow used by the app and terminal.
- `bo_loop.py` — Gaussian-process model, Bayesian optimisation, simulation, and saved-data handling.
- `pro_alab_pyduino.py` — simple Arduino v2 hardware functions; no ML or terminal prompts.
- `run_experiment.py` — terminal-controlled experiment using the shared session.
- `alab_pro_ard_scetch/alab_pro_ard_scetch.ino` — Arduino firmware required by the hardware functions.
- `requirements.txt` — Python dependencies for pip users.
- `pyproject.toml` and `uv.lock` — project metadata and locked dependencies for uv users.
- `data/results.csv` and `data/target.json` — saved experiments and target colour.

Data defaults to `data/`. Set `ALAB_DATA_DIR` to use another directory; simulation data is kept separately in `data/simulation`.

## Terminal experiment

Hardware:

```bash
python run_experiment.py
```

Simulation:

```bash
python run_experiment.py --simulate
```

With uv:

```bash
uv run python run_experiment.py
uv run python run_experiment.py --simulate
```

Use `ALAB_DATA_DIR` to keep simulation output separate from real measurements.

Upload `alab_pro_ard_scetch/alab_pro_ard_scetch.ino` with the Arduino IDE before using hardware, and close the Arduino IDE Serial Monitor before connecting.
