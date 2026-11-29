"""Manual terminal workflow for the colour lab.

Run from alab_pro_git:
    uv run --with numpy python run_experiment.py
    uv run --with numpy python run_experiment.py --simulate
"""

import sys

from lab_session import LabSession


def choose_port():
    ports = LabSession.available_ports()
    if not ports:
        raise RuntimeError("No serial ports found")
    for index, port in enumerate(ports):
        print(index, port["label"])
    return ports[int(input("Select port number: "))]["device"]


def loop(session):
    port = None if session.simulate else choose_port()
    print(session.connect(port))

    input("Press Enter to flush the pump lines: ")
    print(session.flush())

    input("Place the white reference, then press Enter to calibrate: ")
    print(session.calibrate())

    if session.target_rgb is None or input(
        "Measure a new target colour? [y/N]: "
    ).strip().lower() == "y":
        input("Place the reference sample, then press Enter: ")
        result = session.measure_reference(samples=5)
        print("Target RGB:", tuple(round(value, 1) for value in result["rgb"]))

    while True:
        view = session.model_view()
        recipe = view["suggestion"]
        print(f"Suggested red/blue/green recipe: {recipe[:3]} ms")
        command = input(
            "Press Enter to pump, 'm' for manual times, or 'q' to quit: "
        ).strip().lower()
        if command == "q":
            break
        if command == "m":
            red_ms = int(input("Red pump time (ms): "))
            blue_ms = int(input("Blue pump time (ms): "))
            recipe = session.recipe_from_times(red_ms, blue_ms)

        session.pump(recipe)
        input("Pumping done. Place the cuvette, then press Enter to measure: ")
        result = session.measure()
        print(
            f"RGB={result['rgb']} score={result['score']:.1f} "
            f"recipe={result['recipe'][:3]} ms"
        )


def main():
    # lab/ owns its own data by default; ALAB_DATA_DIR can override the location.
    session = LabSession(simulate="--simulate" in sys.argv)
    try:
        loop(session)
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        session.disconnect()


if __name__ == "__main__":
    main()
