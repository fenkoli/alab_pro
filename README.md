# Colour lab

Run all commands from this `alab_pro_git` directory.

## Files

- `app.py` — Streamlit user interface, including the triangle plots and RGB colour swatches.
- `lab_session.py` — shared experiment workflow used by the app and terminal.
- `bo_loop.py` — Gaussian-process model, Bayesian optimisation, simulation, and saved-data handling.
- `pro_alab_pyduino.py` — simple Arduino v2 hardware functions; no ML or terminal prompts.
- `run_experiment.py` — terminal-controlled experiment using the shared session.
- `ard_loop_scetch_v2/ard_loop_scetch_v2.ino` — Arduino firmware required by the hardware functions.
- `data/results.csv` and `data/target.json` — saved experiments and target colour.

Data defaults to `data/`. Set `ALAB_DATA_DIR` to use another directory; simulation data is kept separately in `data/simulation`.

## Streamlit app

```bash
uv run --with streamlit --with numpy --with matplotlib streamlit run app.py
```

Simulation:

```bash
ALAB_DATA_DIR="$PWD/data/simulation" uv run --with streamlit --with numpy --with matplotlib streamlit run app.py
```

## Terminal experiment

```bash
uv run --with numpy python run_experiment.py
uv run --with numpy python run_experiment.py --simulate
```

Upload the v2 Arduino sketch before using hardware, and close Arduino IDE's Serial Monitor before connecting.
