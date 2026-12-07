# Session workflow for the new terminal and Streamlit colour-lab interfaces.
#
# All hardware I/O is delegated to pro_alab_pyduino.py. The local bo_loop.py
# provides the Gaussian-process model and data persistence. This module contains
# no user prompts, so the same session methods work in both interfaces.

import os
import sys
from pathlib import Path

import numpy as np

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import bo_loop
import pro_alab_pyduino as hardware

DEFAULT_DATA_DIR = Path(
    os.environ.get("ALAB_DATA_DIR", str(APP_DIR / "data"))
)


class LabSession:
    # One connected lab session.
    #
    # Exactly one LabSession should live in st.session_state; creating a new one
    # for every Streamlit rerun would reset the Arduino and discard history.

    def __init__(self, simulate=False, sim_seed=0, data_dir=None):
        self.simulate = simulate
        self.sim_seed = sim_seed
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.data_csv = self.data_dir / "results.csv"
        self.target_json = self.data_dir / "target.json"

        self.connection = None
        self.port = None
        self.connected = False
        self.pending_recipe = None
        self.last_result = None
        self.target = None
        self.history_loaded = 0
        self.history_skipped = 0

        # The model keeps its configuration and measurement history in globals.
        bo_loop.PLOT = False
        bo_loop.DATA_CSV = self.data_csv
        bo_loop.TARGET_JSON = self.target_json
        if simulate:
            bo_loop.init_simulation(sim_seed)
        self.reload_model()

    @staticmethod
    def available_ports():
        # Human-friendly serial-port choices for the UI and terminal.
        return [
            {"device": port.device, "label": f"{port.device} — {port.description}"}
            for port in hardware.list_serial_ports()
        ]

    def connect(self, port=None):
        if self.connected:
            return "Already connected"
        if self.simulate:
            self.port = "simulated Arduino"
            self.connected = True
            return "Simulation connected"
        if not port:
            raise ValueError("Choose a serial port first")
        self.connection = hardware.open_connection(port)
        self.port = port
        self.connected = True
        return f"Connected to {port}"

    def disconnect(self):
        hardware.close_connection(self.connection)
        self.connection = None
        self.port = None
        self.connected = False
        self.pending_recipe = None

    def _require_connection(self):
        if not self.connected:
            raise RuntimeError("Connect to the Arduino first")

    def _require_target(self):
        if bo_loop.TARGET_RGB is None:
            raise RuntimeError("Measure or load a target colour first")

    @staticmethod
    def recipe_from_times(red_ms, blue_ms):
        # Two pump times -> [red, blue, derived green, unused] in ms.
        red_ms, blue_ms = int(round(red_ms)), int(round(blue_ms))
        if red_ms < 0 or blue_ms < 0:
            raise ValueError("Pump times cannot be negative")
        if red_ms + blue_ms > bo_loop.TOTAL_MS:
            raise ValueError(
                f"red + blue must be at most {bo_loop.TOTAL_MS} ms "
                "so that green is not negative"
            )
        for value in (red_ms, blue_ms):
            if value % bo_loop.STEP_MS:
                raise ValueError(
                    f"Use multiples of {bo_loop.STEP_MS} ms for pump times"
                )
        green_ms = bo_loop.TOTAL_MS - red_ms - blue_ms
        return [red_ms, blue_ms, green_ms, 0]

    def flush(self):
        self._require_connection()
        if self.simulate:
            return "Simulated pump-line flush complete"
        hardware.flush_pumps(self.connection)
        return "Pump-line flush complete"

    def calibrate(self):
        self._require_connection()
        if self.simulate:
            return "Simulated colour-sensor calibration complete"
        hardware.calibrate_sensor(self.connection)
        return "Colour-sensor calibration complete"

    def measure_reference(self, samples=5):
        # Measure the reference sample and save data/target.json.
        self._require_connection()
        samples = int(samples)
        if samples < 2:
            raise ValueError("Take at least two reference samples")

        recipe = list(bo_loop.SIM_REFERENCE_RECIPE) if self.simulate else [0, 0, 0, 0]
        if self.simulate:
            measured = [bo_loop.simulate_rgb(recipe) for _ in range(samples)]
        else:
            measured = hardware.measure_reference(self.connection, samples)

        array = np.asarray(measured, dtype=float)
        mean = array.mean(axis=0)
        std = array.std(axis=0, ddof=1)
        bo_loop.set_target(mean, std)
        self.target = bo_loop.save_target(mean, std, recipe, samples)
        # Re-score any existing experiments against the new target.
        self.reload_model()
        return {
            "rgb": bo_loop.TARGET_RGB.tolist(),
            "per_channel_std": std.tolist(),
            "samples": measured,
        }

    def reload_model(self):
        # Load the target and CSV history into the in-memory measurement list.
        bo_loop.DATA_CSV = self.data_csv
        bo_loop.TARGET_JSON = self.target_json
        bo_loop.reset_measurements()
        self.target = None
        self.history_loaded = self.history_skipped = 0
        if self.target_json.exists():
            self.target = bo_loop.load_target(self.target_json)
            self.history_loaded, self.history_skipped = bo_loop.load_history(
                self.data_csv, verbose=False
            )

    def model_view(self):
        # Return prediction, uncertainty and acquisition arrays for plotting.
        self._require_target()
        predicted_scores, predicted_score_std = bo_loop.train_and_evaluate(
            bo_loop.measurements,
            bo_loop.SCORE_PRIOR_MEAN,
            bo_loop.SCORE_PRIOR_STD,
            bo_loop.MEASUREMENT_NOISE,
            bo_loop.CORRELATION_LENGTH_CELLS,
            plot=False,
        )
        invalid = bo_loop.invalid_mask()
        valid = ~invalid
        acquisition = (
            predicted_scores
            + bo_loop.EXPLORATION_WEIGHT * predicted_score_std
        )

        red_index, blue_index = bo_loop.argmaxN(
            np.where(invalid, -np.inf, acquisition), 2
        )
        best_score_grid = np.where(invalid, -np.inf, predicted_scores)
        best_red_index, best_blue_index = bo_loop.argmaxN(best_score_grid, 2)

        # NaN cells are blank in matplotlib; -inf is only for argmax above.
        return {
            "prediction": np.where(valid, predicted_scores, np.nan),
            "uncertainty": np.where(valid, predicted_score_std, np.nan),
            "acquisition": np.where(valid, acquisition, np.nan),
            "suggestion": bo_loop.grid_pump_ms(red_index, blue_index),
            "suggestion_index": (int(red_index), int(blue_index)),
            "predicted_recipe": bo_loop.grid_pump_ms(
                best_red_index, best_blue_index
            ),
            "predicted_score": float(
                best_score_grid[best_red_index, best_blue_index]
            ),
        }

    def pump(self, recipe):
        # Pump one recipe and wait for DONE; measurement is a separate action.
        self._require_connection()
        self._require_target()
        if self.pending_recipe is not None:
            raise RuntimeError(
                "Measure the current pending recipe before pumping another one"
            )
        if len(recipe) != 4:
            raise ValueError("A recipe needs four pump times")
        red_ms, blue_ms, green_ms, unused_ms = [
            int(round(value)) for value in recipe
        ]
        recipe = self.recipe_from_times(red_ms, blue_ms)
        if green_ms != recipe[2] or unused_ms != 0:
            raise ValueError(
                "Green must be total - red - blue and the fourth pump must be 0"
            )

        self.pending_recipe = recipe
        if not self.simulate:
            hardware.run_recipe(self.connection, recipe)
        return recipe

    def measure(self):
        # Read the pumped sample, save CSV, and add it to the ML model.
        self._require_connection()
        self._require_target()
        if self.pending_recipe is None:
            raise RuntimeError("Pump a recipe before measuring")

        recipe = self.pending_recipe
        if self.simulate:
            rgb = bo_loop.simulate_rgb(recipe)
        else:
            rgb = hardware.read_rgb(self.connection)

        score = bo_loop.score(rgb)
        bo_loop.save_result(recipe, rgb)
        bo_loop.add_measurement(recipe, rgb)
        self.history_loaded += 1
        self.pending_recipe = None
        self.last_result = {
            "recipe": recipe,
            "rgb": rgb,
            "score": score,
            "measurement_number": len(bo_loop.measurements),
        }
        return self.last_result

    def history(self):
        # Measurement dictionaries from bo_loop, oldest first.
        return list(bo_loop.measurements)

    @property
    def target_rgb(self):
        return None if bo_loop.TARGET_RGB is None else bo_loop.TARGET_RGB.tolist()

    @property
    def total_ms(self):
        return bo_loop.TOTAL_MS

    @property
    def step_ms(self):
        return bo_loop.STEP_MS

    @property
    def exploration_weight(self):
        return bo_loop.EXPLORATION_WEIGHT
