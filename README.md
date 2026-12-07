# Colour lab

Run all commands from the repository root (the folder containing `app.py`).

Requires Python 3.10 or newer.

## Experiment workflow (app with hardware)

Upload the Arduino sketch (alab_pro_ard_scetch/alab_pro_ard_scetch.ino) to the board and start the app (see the app and dependency instructions below), then follow the workflow:

0. **Connect Arduino** — connect the Arduino to the right port in the sidebar.
1. **Flush pumps** — put the pump lines in the flush container and click **Flush pumps**.
2. **Calibrate sensor** — place the white calibration reference in the sensor and click **Calibrate sensor**.
3. **Measure target** — place the reference sample in the cuvette and click **Measure target**. The target is saved to `data/target.json`.
4. **Pump sample** — place an empty cuvette under the pump outlet, then click **Pump suggested recipe** or enter manual pump times.
5. **Measure sample** — place the cuvette in the colour sensor and click **Measure pending sample**. The result is added to `data/results.csv`.
6. **Get the next suggestion** — the model updates and shows the next recommended recipe under **Next experiment**.
7. **Repeat** — go back to step 4: pump the suggested recipe, measure the sample, and let the model suggest the next measurement.

The target is measured once at the start of a run. The repeating loop is:

**pump sample → measure sample → model suggests next recipe → pump sample …**

If you start a new run with a different reference sample, repeat step 3.

In simulation mode, the same buttons work, but the readings are generated instead of coming from the Arduino.

## Install dependencies

Choose **one** option. This is only needed once. Simulation uses the same packages, so there is no separate installation for it.

### Option A: pip + venv

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

This creates a local `.venv` and installs every runtime package from `requirements.txt`. Activate the environment whenever you open a new terminal.

### Option B: uv

Install uv from <https://docs.astral.sh/uv/> if it is not already available.

```bash
uv sync
```

`uv sync` creates a local `.venv` from `pyproject.toml` and `uv.lock` and installs the locked packages. The `.venv` is not stored in the repository.

## 2. Run the program

Run all commands from the repository root.

For pip users, activate the environment first:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

### App — hardware

Starts the Streamlit interface for calibration, target measurement, pumping, and plotting.

```bash
python -m streamlit run app.py
```

With uv:

```bash
uv run streamlit run app.py
```

### Terminal — hardware

Runs the same experiment workflow in the terminal.

```bash
python run_experiment.py
```

With uv:

```bash
uv run python run_experiment.py
```

### Simulation — no hardware

Uses the bundled simulation data and generated colour readings instead of the Arduino.

App:

```bash
ALAB_DATA_DIR="$PWD/data/simulation" python -m streamlit run app.py
```

Windows PowerShell:

```powershell
$env:ALAB_DATA_DIR="$PWD/data/simulation"; python -m streamlit run app.py
```

With uv:

```bash
ALAB_DATA_DIR="$PWD/data/simulation" uv run streamlit run app.py
```

Tick **Simulate hardware** in the sidebar after the app opens. The simulation data already includes a target and a few measurements.

Terminal:

```bash
python run_experiment.py --simulate
```

With uv:

```bash
uv run python run_experiment.py --simulate
```

Use `ALAB_DATA_DIR` if you want to keep simulation output separate from real measurements.

## Files

- `app.py` — Streamlit user interface, including the triangle plots and RGB colour swatches.
- `lab_session.py` — shared experiment workflow used by the app and terminal.
- `bo_loop.py` — Gaussian-process model, Bayesian optimisation, simulation, and saved-data handling.
- `pro_alab_pyduino.py` — simple Arduino v2 hardware functions; no ML or terminal prompts.
- `run_experiment.py` — terminal-controlled experiment using the shared session.
- `alab_pro_ard_scetch/alab_pro_ard_scetch.ino` — Arduino firmware required by the hardware functions.
- `requirements.txt` — Python dependencies for pip users.
- `pyproject.toml` and `uv.lock` — project metadata and locked dependencies for uv users.
- `THIRD_PARTY_NOTICES.md` — license notice for adapted third-party code.
- `data/results.csv` and `data/target.json` — saved experiments and target colour.

Data defaults to `data/`. Set `ALAB_DATA_DIR` to use another directory; simulation data is kept separately in `data/simulation`.

## Acknowledgements

The Gaussian-process and Bayesian-optimisation code in `bo_loop.py` is adapted
from the `BO.ipynb` notebook in [AIforCHEM](https://github.com/mcaroba/AIforCHEM)
by Miguel A. Caro. AIforCHEM is released under the MIT License; the full notice
is in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Upload `alab_pro_ard_scetch/alab_pro_ard_scetch.ino` with the Arduino IDE before using hardware, and close the Arduino IDE Serial Monitor before connecting.
