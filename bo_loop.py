#!/usr/bin/env python3
"""Bayesian-optimisation loop for the colour-mixing autonomous lab.

Adapted from BO.ipynb (Miguel A. Caro, Aalto University) and the original
Python-Arduino loop. This module provides both the app's Bayesian model and a
standalone terminal workflow.

Model
-----
The Gaussian process and acquisition function are the ones from BO.ipynb:

    predicted_scores, predicted_score_std = train_and_evaluate(...)
    acquisition = predicted_scores + EXPLORATION_WEIGHT * predicted_score_std
    red_index, blue_index = argmaxN(acquisition, 2)

The notebook's 6x7 grid of (graphitization, quenching) indices is replaced by a
grid of pump times (GRID_SHAPE below):

    t1 = pump 0 (red)     0 .. TOTAL_MS in STEP_MS steps
    t2 = pump 1 (blue)    0 .. TOTAL_MS in STEP_MS steps
    t3 = TOTAL_MS - t1 - t2   (green, derived so the total volume is constant)
    t4 = 0                    (fourth pump unused)

Grid cells with t1 + t2 > TOTAL_MS have no valid green time; they are masked
out of the acquisition function only.

The pump indices are stored 0-based here (the notebook used 1-based), so the
notebook's "+1" offsets are removed.

Objective
---------
The lab must reproduce a reference colour, so the objective is minus the
Euclidean distance between the measured and reference RGB:

    score = -||rgb - TARGET_RGB||        (higher is better)

This objective is stored directly in each measurement's score field. The
notebook's redundant v multiplier is omitted because it was always 1.0.

Target colour
-------------
The reference is measured, not hard-coded.  Put the reference sample in the
cuvette and run:

    python bo_loop.py --measure-target

This sends "RUN 0 0 0 0" (all pumps zero: the sketch skips them and only takes
a reading) several times and stores the mean RGB plus its repeatability in
data/target.json. The repeatability also seeds the GP MEASUREMENT_NOISE prior.
Normal runs load data/target.json.

Usage
-----
    python bo_loop.py --simulate --measure-target     # make a simulated target
    python bo_loop.py --simulate --cycles 30          # run without hardware
    python bo_loop.py                                 # real hardware, Ctrl-C stops
    python bo_loop.py --measure-target                # measure the reference

Requires numpy (and matplotlib for --plot) on top of pyserial, e.g.:

    uv run --with numpy --with matplotlib python bo_loop.py --simulate --cycles 30
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import numpy as np
except ImportError:  # pragma: no cover
    raise SystemExit(
        "numpy is required. Run e.g.:\n"
        "    uv run --with numpy --with matplotlib python bo_loop.py --simulate")

try:  # only needed for real hardware; --simulate works without pyserial
    import serial
    import serial.tools.list_ports
except ImportError:  # pragma: no cover
    serial = None


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_CSV = SCRIPT_DIR / "data" / "results.csv"
TARGET_JSON = SCRIPT_DIR / "data" / "target.json"

TOTAL_MS = 3000                  # total pumping time (cuvette volume, fixed)
STEP_MS = 100                    # grid resolution
GRID_SHAPE = (TOTAL_MS // STEP_MS + 1, TOTAL_MS // STEP_MS + 1)  # (31, 31)

EXPLORATION_WEIGHT = 2.0         # exploration / exploitation trade-off
CORR_LEN_MS = 600.0              # kernel correlation length
CORRELATION_LENGTH_CELLS = CORR_LEN_MS / STEP_MS

# GP priors. Scores are negative distances in RGB space, so a score of 0 is a
# perfect match and -441 is the worst possible (black vs white).
SCORE_PRIOR_MEAN = -250.0        # expected score
SCORE_PRIOR_STD = 150.0          # expected score range
MEASUREMENT_NOISE = 25.0         # replaced by reference repeatability
MIN_MEASUREMENT_NOISE = 1.0      # never let the noise prior collapse to zero

TARGET_RGB = None                # loaded from data/target.json
PLOT = False                     # overridden by --plot

# In-memory measurement history, rebuilt from results.csv when a session opens.
measurements = []


# --------------------------------------------------------------------------- #
# Gaussian process equations from BO.ipynb cell 0, with lab-specific names
# --------------------------------------------------------------------------- #

def cov(red_index_1, blue_index_1, red_index_2, blue_index_2,
        score_prior_std, correlation_length_cells):
    return score_prior_std**2 * np.exp(
        -0.5 * (
            (red_index_1 - red_index_2)**2
            + (blue_index_1 - blue_index_2)**2
        ) / correlation_length_cells**2
    )


def train_and_evaluate(measurements, score_prior_mean, score_prior_std,
                       measurement_noise, correlation_length_cells, plot=False):
    """Fit the GP and return grids of predicted scores and their standard deviation."""
    observed_scores = np.array(
        [entry["score"] for entry in measurements], dtype=float
    )

    # Covariance between every pair of grid evaluation points.
    n_grid = int(np.prod(GRID_SHAPE))
    cov_grid = np.zeros([n_grid, n_grid])
    for flat_index_1 in range(0, n_grid):
        red_index_1 = flat_index_1 % GRID_SHAPE[0]
        blue_index_1 = flat_index_1 // GRID_SHAPE[0]
        cov_grid[flat_index_1, flat_index_1] = score_prior_std**2
        for flat_index_2 in range(flat_index_1 + 1, n_grid):
            red_index_2 = flat_index_2 % GRID_SHAPE[0]
            blue_index_2 = flat_index_2 // GRID_SHAPE[0]
            cov_grid[flat_index_1, flat_index_2] = cov(
                red_index_1, blue_index_1, red_index_2, blue_index_2,
                score_prior_std, correlation_length_cells,
            )
            cov_grid[flat_index_2, flat_index_1] = cov_grid[
                flat_index_1, flat_index_2
            ]

    # Covariance between measured points, including their observation noise.
    noise_std = np.zeros(len(measurements)) + measurement_noise
    cov_measurements = np.zeros([len(measurements), len(measurements)])
    for measured_index_1 in range(0, len(measurements)):
        red_index_1 = measurements[measured_index_1]["red_index"]
        blue_index_1 = measurements[measured_index_1]["blue_index"]
        cov_measurements[measured_index_1, measured_index_1] = (
            score_prior_std**2 + noise_std[measured_index_1]**2
        )
        for measured_index_2 in range(measured_index_1 + 1, len(measurements)):
            red_index_2 = measurements[measured_index_2]["red_index"]
            blue_index_2 = measurements[measured_index_2]["blue_index"]
            cov_measurements[measured_index_1, measured_index_2] = cov(
                red_index_1, blue_index_1, red_index_2, blue_index_2,
                score_prior_std, correlation_length_cells,
            )
            cov_measurements[measured_index_2, measured_index_1] = (
                cov_measurements[measured_index_1, measured_index_2]
            )

    inverse_cov_measurements = np.linalg.pinv(cov_measurements)

    # Covariance between grid evaluation points and measured points.
    cov_grid_measurements = np.zeros([n_grid, len(measurements)])
    alphas = np.dot(
        inverse_cov_measurements, observed_scores - score_prior_mean
    )
    predicted_scores_flat = np.zeros(n_grid)
    for flat_index_1 in range(0, n_grid):
        red_index_1 = flat_index_1 % GRID_SHAPE[0]
        blue_index_1 = flat_index_1 // GRID_SHAPE[0]
        covariances = np.zeros(len(measurements))
        for measured_index_2 in range(0, len(measurements)):
            red_index_2 = measurements[measured_index_2]["red_index"]
            blue_index_2 = measurements[measured_index_2]["blue_index"]
            covariances[measured_index_2] = cov(
                red_index_1, blue_index_1, red_index_2, blue_index_2,
                score_prior_std, correlation_length_cells,
            )
        cov_grid_measurements[flat_index_1, :] = covariances
        predicted_scores_flat[flat_index_1] = score_prior_mean + np.dot(
            alphas, covariances
        )

    # The diagonal is the prediction variance at each grid evaluation point.
    cov_prediction = cov_grid - np.dot(
        np.dot(cov_grid_measurements, inverse_cov_measurements),
        np.transpose(cov_grid_measurements),
    )

    red_ms_grid = np.zeros(GRID_SHAPE)
    blue_ms_grid = np.zeros(GRID_SHAPE)
    predicted_scores = np.zeros(GRID_SHAPE)
    predicted_score_std = np.zeros(GRID_SHAPE)
    for blue_index in range(0, GRID_SHAPE[1]):
        for red_index in range(0, GRID_SHAPE[0]):
            flat_index = red_index + blue_index * GRID_SHAPE[0]
            red_ms_grid[red_index, blue_index] = red_index * STEP_MS
            blue_ms_grid[red_index, blue_index] = blue_index * STEP_MS
            predicted_scores[red_index, blue_index] = predicted_scores_flat[
                flat_index
            ]
            predicted_score_std[red_index, blue_index] = np.sqrt(
                max(cov_prediction[flat_index, flat_index], 0.0)
            )

    if plot:
        _plot_model(
            red_ms_grid, blue_ms_grid, predicted_scores, predicted_score_std
        )

    return predicted_scores, predicted_score_std


def _plot_model(red_ms_grid, blue_ms_grid, predicted_scores,
                predicted_score_std):
    """Notebook-style prediction/uncertainty plot, with axes in pump ms."""
    import matplotlib as mpl
    import matplotlib.pyplot as plt

    cmaplist = [(0.5, 0, 1, 1), (0, 0, 1, 1), (0, 1, 0, 1), (1, 1, 0, 1), (1, 0, 0, 1)]
    cmap = mpl.colors.LinearSegmentedColormap.from_list('Custom cmap', cmaplist, 20)
    extent = (-STEP_MS / 2, TOTAL_MS + STEP_MS / 2,
              -STEP_MS / 2, TOTAL_MS + STEP_MS / 2)

    fig, axs = plt.subplots(1, 2, figsize=(15, 5))
    panels = (
        (axs[0], predicted_scores, "Model prediction (score = -colour distance)"),
        (axs[1], predicted_score_std, "Model uncertainty"),
    )
    for ax, field, title in panels:
        ax.set_aspect('equal', 'box')
        ax.set_title(title)
        ax.set_xlabel("Red pump (ms)")
        ax.set_ylabel("Blue pump (ms)")
        psm = ax.imshow(field.T, rasterized=True, cmap=cmap, interpolation="none",
                        origin="lower", aspect="auto", extent=extent)
        fig.colorbar(psm, ax=ax)
        ax.plot(red_ms_grid.flatten(), blue_ms_grid.flatten(), "+",
                color="grey", markersize=3)
        measured_red_ms = [
            entry["red_index"] * STEP_MS for entry in measurements
        ]
        measured_blue_ms = [
            entry["blue_index"] * STEP_MS for entry in measurements
        ]
        ax.plot(measured_red_ms, measured_blue_ms, "x", markersize=8,
                markeredgewidth=3, color="black")
        ax.plot(measured_red_ms, measured_blue_ms, "x", markersize=6,
                markeredgewidth=1, color="red")

    plt.show()


def argmaxN(A, N):
    #This function finds the location of a maximum for an N-dimensional array (BO.ipynb cell 3)."""
    s = A.shape
    new_shp = s[:-N] + (np.prod(s[-N:]),)
    max_idx = A.reshape(new_shp).argmax(-1)
    return np.unravel_index(max_idx, s[-N:])


# --------------------------------------------------------------------------- #
# Objective and target colour
# --------------------------------------------------------------------------- #

def score(rgb):
    """Higher is better: minus the distance to the reference colour."""
    if TARGET_RGB is None:
        raise RuntimeError(
            "No target colour yet. Run `python bo_loop.py --measure-target` "
            f"first (it writes {TARGET_JSON.name}).")
    return -float(np.linalg.norm(np.asarray(rgb, dtype=float) - TARGET_RGB))


def set_target(rgb, per_channel_std=None):
    """Set the reference colour in memory (used by --measure-target)."""
    global TARGET_RGB, MEASUREMENT_NOISE
    TARGET_RGB = np.asarray(rgb, dtype=float)
    if per_channel_std is not None:
        noise = float(np.linalg.norm(np.asarray(per_channel_std, dtype=float)))
        MEASUREMENT_NOISE = max(noise, MIN_MEASUREMENT_NOISE)


def save_target(rgb, per_channel_std, recipe, n_samples):
    TARGET_JSON.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "rgb": [float(v) for v in rgb],
        "per_channel_std": [float(v) for v in per_channel_std],
        "recipe_ms": [int(v) for v in recipe],
        "n_samples": int(n_samples),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    with open(TARGET_JSON, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    return doc


def load_target(path=None):
    global TARGET_RGB, MEASUREMENT_NOISE
    path = TARGET_JSON if path is None else Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Measure the reference sample first:\n"
            f"    python {Path(__file__).name} --measure-target")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    set_target(doc["rgb"], doc.get("per_channel_std"))
    return doc


# --------------------------------------------------------------------------- #
# Grid helpers, acquisition, history
# --------------------------------------------------------------------------- #

def grid_pump_ms(red_index, blue_index):
    """Grid indices -> red, blue, derived green and unused pump times in ms."""
    red_ms = int(red_index) * STEP_MS
    blue_ms = int(blue_index) * STEP_MS
    green_ms = TOTAL_MS - red_ms - blue_ms
    return [red_ms, blue_ms, green_ms, 0]


def invalid_mask():
    """True where red + blue exceeds TOTAL_MS, making green time negative."""
    red_ms_grid = np.arange(GRID_SHAPE[0])[:, None] * STEP_MS
    blue_ms_grid = np.arange(GRID_SHAPE[1])[None, :] * STEP_MS
    return (red_ms_grid + blue_ms_grid) > TOTAL_MS


def plan():
    """One BO step: where to measure next, and where the model thinks the
    optimum is (both masked to the physically valid grid cells)."""
    predicted_scores, predicted_score_std = train_and_evaluate(
        measurements,
        SCORE_PRIOR_MEAN,
        SCORE_PRIOR_STD,
        MEASUREMENT_NOISE,
        CORRELATION_LENGTH_CELLS,
        plot=PLOT,
    )
    mask = invalid_mask()

    acquisition = np.where(
        mask,
        -np.inf,
        predicted_scores + EXPLORATION_WEIGHT * predicted_score_std,
    )
    red_index, blue_index = argmaxN(acquisition, 2)

    # Current best prediction of the model itself.
    best_score_grid = np.where(mask, -np.inf, predicted_scores)
    best_red_index, best_blue_index = argmaxN(best_score_grid, 2)

    return {
        "recipe": grid_pump_ms(red_index, blue_index),
        "predicted_recipe": grid_pump_ms(best_red_index, best_blue_index),
        "predicted_score": float(
            best_score_grid[best_red_index, best_blue_index]
        ),
    }


def add_measurement(recipe_ms, rgb):
    """Append one hardware or simulation measurement."""
    red_index = int(round(float(recipe_ms[0]) / STEP_MS))
    blue_index = int(round(float(recipe_ms[1]) / STEP_MS))
    measurements.append({
        "red_index": red_index,
        "blue_index": blue_index,
        "score": score(rgb),
        "rgb": [int(value) for value in rgb],
        "recipe_ms": [int(value) for value in recipe_ms],
    })


def reset_measurements():
    measurements.clear()


def _valid_history_entry(recipe_ms, tol=1e-6):
    """Keep only rows that belong to this recipe parameterisation."""
    red_ms, blue_ms, green_ms, unused_ms = recipe_ms
    if abs(unused_ms) > tol:
        return False
    if abs(green_ms - (TOTAL_MS - red_ms - blue_ms)) > tol:
        return False
    for value in (red_ms, blue_ms, green_ms):
        if value < -tol or value > TOTAL_MS + tol:
            return False
        if abs(value / STEP_MS - round(value / STEP_MS)) > tol:
            return False
    return True


def load_history(path=None, verbose=True):
    """Rebuild in-memory measurements from results.csv so runs can resume."""
    reset_measurements()
    path = DATA_CSV if path is None else Path(path)
    if not path.exists():
        return 0, 0
    loaded = skipped = 0
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                recipe_ms = [
                    float(row[k])
                    for k in ("t1_ms", "t2_ms", "t3_ms", "t4_ms")
                ]
                rgb = [float(row[k]) for k in ("r", "g", "b")]
            except (KeyError, TypeError, ValueError):
                skipped += 1
                continue
            if not _valid_history_entry(recipe_ms):
                skipped += 1
                continue
            add_measurement(recipe_ms, rgb)
            loaded += 1
    if verbose and (loaded or skipped):
        print(f"history: loaded {loaded} measurement(s), skipped {skipped} "
              f"row(s) that do not fit the 3-pump / fixed-total recipe")
    return loaded, skipped


# --------------------------------------------------------------------------- #
# Hardware and CSV I/O for this file's standalone terminal workflow
# --------------------------------------------------------------------------- #

def creating_ard_connection(port=None):
    if serial is None:
        raise RuntimeError("pyserial is not installed: pip install pyserial "
                           "(or use --simulate)")
    if port is None:
        ports = serial.tools.list_ports.comports()
        for i, one in enumerate(ports):
            print(i, str(one))
        if not ports:
            raise RuntimeError("no serial ports found")
        port = ports[int(input("Select port number: "))].device

    con = serial.Serial()
    con.baudrate = 9600
    con.timeout = 1
    con.port = port
    con.open()
    return con


def sent_seconds(connection, pump_instructions):
    pump_times = " ".join(str(int(round(t))) for t in pump_instructions)
    connection.write(f"RUN {pump_times}\n".encode("ascii"))


def read_result(connection):
    while True:
        line = connection.readline().decode("ascii", "ignore").strip()
        if line.startswith("RGB "):
            return [int(value) for value in line.split()[1:4]]


def measure(connection, pump_ms, simulate=False):
    """One cycle: pump, then read RGB (or fake it in simulation)."""
    if simulate:
        return simulate_rgb(pump_ms)
    connection.reset_input_buffer()   # drop any stale line from a previous run
    sent_seconds(connection, pump_ms)
    return read_result(connection)


def save_result(pump_ms, rgb_result):
    filepath = DATA_CSV
    filepath.parent.mkdir(parents=True, exist_ok=True)
    file_exists = filepath.exists()
    with open(filepath, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["t1_ms", "t2_ms", "t3_ms", "t4_ms", "r", "g", "b"])
        writer.writerow([*[int(round(t)) for t in pump_ms], *rgb_result])


# --------------------------------------------------------------------------- #
# Simulation (--simulate): smooth Beer-Lambert style ground truth
# --------------------------------------------------------------------------- #

# Absorbance per unit fraction for the red, blue and green liquids.
SIM_K = np.array([
    [0.10, 1.60, 1.40],
    [1.60, 1.40, 0.10],
    [0.10, 0.10, 1.50],
])
SIM_DEPTH = 1.2
SIM_NOISE = 8.0
SIM_REFERENCE_RECIPE = [1200, 900, 900, 0]   # hidden "reference sample"
_sim_rng = None


def init_simulation(seed=0):
    global _sim_rng
    _sim_rng = np.random.default_rng(seed)


def simulate_rgb(pump_ms):
    if _sim_rng is None:
        init_simulation(0)
    t = np.asarray(pump_ms[:3], dtype=float)
    total = float(t.sum())
    fractions = t / total if total > 0 else np.zeros(3)
    absorbance = (fractions @ SIM_K) * SIM_DEPTH
    rgb = 255.0 * np.exp(-absorbance) + _sim_rng.normal(0.0, SIM_NOISE, 3)
    return [int(v) for v in np.clip(np.rint(rgb), 0, 255)]


# --------------------------------------------------------------------------- #
# Workflows
# --------------------------------------------------------------------------- #

def measure_target(args, connection):
    recipe = list(args.target_recipe)
    if args.simulate and sum(recipe) == 0:
        recipe = list(SIM_REFERENCE_RECIPE)
        print(f"simulate: measuring the hidden reference recipe {recipe[:3]}")

    samples = []
    for k in range(args.target_samples):
        rgb = measure(connection, recipe, args.simulate)
        samples.append(rgb)
        print(f"  sample {k + 1}/{args.target_samples}: rgb={tuple(rgb)}")

    arr = np.asarray(samples, dtype=float)
    mean = arr.mean(axis=0)
    std = arr.std(axis=0, ddof=1) if len(samples) > 1 else np.zeros(3)
    doc = save_target(mean, std, recipe, len(samples))
    print(f"target saved to {TARGET_JSON}")
    print(f"  rgb            = {tuple(round(v, 1) for v in doc['rgb'])}")
    print(f"  per-channel std= {tuple(round(v, 2) for v in doc['per_channel_std'])}")
    print(f"  => GP MEASUREMENT_NOISE = {max(np.linalg.norm(std), MIN_MEASUREMENT_NOISE):.1f}")


def wait_for_go():
    while True:
        command = input('Press Enter to start the next cycle (q to stop): ')
        if command.strip().lower() in ("q", "quit", "e", "exit"):
            raise KeyboardInterrupt
        return


def run_loop(args, connection):
    loaded, _ = load_history(DATA_CSV)
    if loaded:
        best_so_far = max(measurements, key=lambda entry: entry["score"])
        print(f"resuming with {loaded} previous measurement(s); "
              f"best score so far {best_so_far['score']:.1f} "
              f"at t={best_so_far['recipe_ms'][:3]}")

    n = 0
    while args.cycles is None or n < args.cycles:
        if args.confirm:
            wait_for_go()

        step = plan()
        recipe = step["recipe"]
        rgb = measure(connection, recipe, args.simulate)
        save_result(recipe, rgb)
        add_measurement(recipe, rgb)
        n += 1

        print(f"[{n}] pumps t1..t3={recipe[:3]} ms  rgb={tuple(rgb)}  "
              f"score={score(rgb):.1f}")
        print(f"     model best: t={step['predicted_recipe'][:3]} ms -> "
              f"score {step['predicted_score']:.1f}")

    print(f"stopped after {n} cycle(s)")


def report(args):
    if not measurements:
        return
    best = max(measurements, key=lambda entry: entry["score"])
    print(f"best measured: score {best['score']:.1f} at t={best['recipe_ms'][:3]} ms "
          f"(rgb={tuple(best['rgb'])})")
    if TARGET_RGB is not None:
        print(f"target rgb: {tuple(round(float(v), 1) for v in TARGET_RGB)}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Bayesian-optimisation loop for the colour-mixing lab "
                    "(adapted from BO.ipynb).")
    parser.add_argument("--simulate", action="store_true",
                        help="use a fake colour response instead of the Arduino")
    parser.add_argument("--cycles", type=int, default=None,
                        help="stop after N cycles (default: run until Ctrl-C)")
    parser.add_argument("--measure-target", action="store_true",
                        help="measure the reference sample and write data/target.json")
    parser.add_argument("--target-recipe", type=int, nargs="+", default=[0, 0, 0, 0],
                        help="pump times used while measuring the target "
                             "(default 0 0 0 0: pumps off, just read the cuvette)")
    parser.add_argument("--target-samples", type=int, default=5,
                        help="number of readings averaged for the target (default 5)")
    parser.add_argument("--port", default=None,
                        help="serial port, e.g. /dev/tty.usbmodem1101 (default: ask)")
    parser.add_argument("--csv", default=None,
                        help=f"results CSV (default {DATA_CSV.relative_to(SCRIPT_DIR)})")
    parser.add_argument("--target-file", default=None,
                        help=f"target JSON (default {TARGET_JSON.relative_to(SCRIPT_DIR)})")
    parser.add_argument("--confirm", action="store_true",
                        help="wait for Enter before every cycle")
    parser.add_argument("--plot", action="store_true",
                        help="show the notebook-style model/uncertainty plot")
    parser.add_argument("--seed", type=int, default=0,
                        help="random seed for --simulate (default 0)")
    parser.add_argument("--beta", type=float, default=None,
                        help=f"override the exploration weight (default {EXPLORATION_WEIGHT})")
    args = parser.parse_args(argv)

    recipe = list(args.target_recipe)[:4]
    recipe += [0] * (4 - len(recipe))
    args.target_recipe = recipe
    return args


def main(argv=None):
    global PLOT, EXPLORATION_WEIGHT, DATA_CSV, TARGET_JSON
    args = parse_args(argv)
    PLOT = args.plot
    if args.beta is not None:
        EXPLORATION_WEIGHT = args.beta
    if args.csv is not None:
        DATA_CSV = Path(args.csv)
    if args.target_file is not None:
        TARGET_JSON = Path(args.target_file)
    if args.simulate:
        init_simulation(args.seed)

    print(f"grid: {GRID_SHAPE[0]}x{GRID_SHAPE[1]} cells, {STEP_MS} ms steps, "
          f"total {TOTAL_MS} ms, exploration weight={EXPLORATION_WEIGHT}")

    connection = None
    try:
        if not args.simulate:
            connection = creating_ard_connection(args.port)

        if args.measure_target:
            measure_target(args, connection)
            return 0

        load_target()
        run_loop(args, connection)
        report(args)
    except KeyboardInterrupt:
        print("\ninterrupted")
        report(args)
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
