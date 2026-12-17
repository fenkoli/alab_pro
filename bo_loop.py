# Bayesian-optimisation  for the colour-mixing autonomous lab.
#
# Adapted from BO.ipynb by Miguel A. Caro (Aalto University,
# https://github.com/mcaroba/AIforCHEM), an AI for Chemistry and Materials
# Science exercise that used Bayesian optimisation to tune graphitization and
# quenching times in simulated carbon-material experiments.


import csv
import json
from datetime import datetime, timezone
from pathlib import Path

try:
    import numpy as np
except ImportError:# pragma: no cover
    raise SystemExit(
        "numpy is required. Install the dependencies from requirements.txt.")



# Configuration


SCRIPT_DIR = Path(__file__).resolve().parent
DATA_CSV = SCRIPT_DIR / "data" / "results.csv"
TARGET_JSON = SCRIPT_DIR / "data" / "target.json"

TOTAL_MS = 3000 # total pumping time (cuvette volume, fixed)
STEP_MS = 100 # grid resolution
GRID_SHAPE = (TOTAL_MS // STEP_MS + 1, TOTAL_MS // STEP_MS + 1)# (31, 31)

EXPLORATION_WEIGHT = 2.0 # controls exploration and exploitation weight
CORR_LEN_MS = 600.0 # kernel correlation length
CORRELATION_LENGTH_CELLS = CORR_LEN_MS / STEP_MS

# GP priors. Scores are negative distances in RGB space, so a score of 0 is a
# perfect match and -441 is the worst possible (black vs white).
SCORE_PRIOR_MEAN = -250.0 # expected score
SCORE_PRIOR_STD = 150.0 # expected score range
MEASUREMENT_NOISE = 25.0 # replaced by reference repeatability
MIN_MEASUREMENT_NOISE = 1.0 # never let the noise prior collapse to zero

TARGET_RGB = None# loaded from data/target.json

# In-memory measurement history, rebuilt from results.csv when a session opens.
measurements = []


## Gaussian process equations


def cov(red_index_1, blue_index_1, red_index_2, blue_index_2,
        score_prior_std, correlation_length_cells):
    return score_prior_std**2 * np.exp(
        -0.5 * (
            (red_index_1 - red_index_2)**2
            + (blue_index_1 - blue_index_2)**2
        ) / correlation_length_cells**2
    )


def train_and_evaluate(measurements, score_prior_mean, score_prior_std,
                       measurement_noise, correlation_length_cells):
    # Fit the GP and return grids of predicted scores and their standard deviation.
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

    predicted_scores = np.zeros(GRID_SHAPE)
    predicted_score_std = np.zeros(GRID_SHAPE)
    for blue_index in range(0, GRID_SHAPE[1]):
        for red_index in range(0, GRID_SHAPE[0]):
            flat_index = red_index + blue_index * GRID_SHAPE[0]
            predicted_scores[red_index, blue_index] = predicted_scores_flat[
                flat_index
            ]
            predicted_score_std[red_index, blue_index] = np.sqrt(
                max(cov_prediction[flat_index, flat_index], 0.0)
            )

    return predicted_scores, predicted_score_std


def argmaxN(A, N):
    # Find the location of a maximum in an N-dimensional array.
    s = A.shape
    new_shp = s[:-N] + (np.prod(s[-N:]),)
    max_idx = A.reshape(new_shp).argmax(-1)
    return np.unravel_index(max_idx, s[-N:])



# Objective and target colour


def score(rgb):
    # Higher is better: minus the distance to the reference colour.
    if TARGET_RGB is None:
        raise RuntimeError(
            "No target colour yet. Measure the reference sample first "
            f"(it writes {TARGET_JSON.name}).")
    return -float(np.linalg.norm(np.asarray(rgb, dtype=float) - TARGET_RGB))


def set_target(rgb, per_channel_std=None):
    # Set the reference colour in memory (used by target measurement and loading).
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
            f"{path} not found. Measure the reference sample first.")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    set_target(doc["rgb"], doc.get("per_channel_std"))
    return doc


# Grid helpers, acquisition, history

def grid_pump_ms(red_index, blue_index):
    # Grid indices -> red, blue, derived green and unused pump times in ms.
    red_ms = int(red_index) * STEP_MS
    blue_ms = int(blue_index) * STEP_MS
    green_ms = TOTAL_MS - red_ms - blue_ms
    return [red_ms, blue_ms, green_ms, 0]


def invalid_mask():
    # True where red + blue exceeds TOTAL_MS, making green time negative.
    red_ms_grid = np.arange(GRID_SHAPE[0])[:, None] * STEP_MS
    blue_ms_grid = np.arange(GRID_SHAPE[1])[None, :] * STEP_MS
    return (red_ms_grid + blue_ms_grid) > TOTAL_MS


def add_measurement(recipe_ms, rgb):
    # Append one hardware or simulation measurement.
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
    # Keep only rows that belong to this recipe parameterisation.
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
    # Rebuild in-memory measurements from results.csv so runs can resume.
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


# CSV output

def save_result(pump_ms, rgb_result):
    filepath = DATA_CSV
    filepath.parent.mkdir(parents=True, exist_ok=True)
    file_exists = filepath.exists()
    with open(filepath, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["t1_ms", "t2_ms", "t3_ms", "t4_ms", "r", "g", "b"])
        writer.writerow([*[int(round(t)) for t in pump_ms], *rgb_result])


# Simulation: smooth Beer-Lambert style ground truth


# Absorbance per unit fraction for the red, blue and green liquids.
SIM_K = np.array([
    [0.10, 1.60, 1.40],
    [1.60, 1.40, 0.10],
    [0.10, 0.10, 1.50],
])
SIM_DEPTH = 1.2
SIM_NOISE = 8.0
SIM_REFERENCE_RECIPE = [1200, 900, 900, 0]# hidden reference sample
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
