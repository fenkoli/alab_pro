# alab_pro

The application and all Python code it uses are contained in this directory.

## Structure

- `app.py` — Streamlit user interface.
- `lab_session.py` — connection, measurement, and experiment-session logic.
- `bo_loop.py` — Gaussian-process/Bayesian-optimisation model and simulation.
- `manual_run/pro_alab_pyduino_loop_v2.py` — terminal-controlled v2 hardware loop; also supplies serial helpers to `lab_session.py`.
- `manual_run/pro_alab_pyduino_loop.py` — older terminal-controlled hardware loop.
- `ard_loop_scetch_v2/ard_loop_scetch_v2.ino` — Arduino firmware for the app and v2 manual loop.
- `data/results.csv` and `data/target.json` — experiment history and measured target.

## Pump mapping

The first three colours are pumped sequentially. Green is derived so that the three times total 3000 ms; the fourth pump is unused.

| Colour | Recipe slot | Arduino pin |
|---|---|---:|
| Red | `t1` | 7 |
| Blue | `t2` | 11 |
| Green | `t3` | 12 |
| Unused | `t4` | 13 |

## Run the app

From this directory:

```bash
uv run --with streamlit --with numpy --with matplotlib streamlit run app.py
```

For simulation, set a separate data directory first:

```bash
ALAB_DATA_DIR="$PWD/data/simulation" uv run --with streamlit --with numpy --with matplotlib streamlit run app.py
```

## Run the v2 hardware loop in the terminal

```bash
uv run python manual_run/pro_alab_pyduino_loop_v2.py
```

Close Arduino IDE's Serial Monitor before connecting. Use the v2 Arduino sketch with the app and v2 manual loop.
