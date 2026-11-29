"""Simple hardware functions for the v2 Arduino protocol.

The Arduino expects RUN -> DONE, CAL -> CAL DONE, and GO -> RGB.
This file contains no terminal loop, ML model, or file persistence.
"""

import time

import serial.tools.list_ports


FLUSH_MS = [1000, 1000, 1000, 0]


def list_serial_ports():
    return list(serial.tools.list_ports.comports())


def open_connection(port=None):
    """Open the Arduino port, optionally asking which port to use."""
    if port is None:
        ports = list_serial_ports()
        if not ports:
            raise RuntimeError("No serial ports found")
        for index, candidate in enumerate(ports):
            print(index, candidate)
        port = ports[int(input("Select port number: "))].device

    connection = serial.Serial()
    connection.baudrate = 9600
    connection.timeout = 1
    connection.port = port
    connection.open()
    time.sleep(2)  # Opening the port resets the Arduino.
    return connection


def close_connection(connection):
    if connection is not None and connection.is_open:
        connection.close()


def _drain_input(connection):
    connection.reset_input_buffer()


def _read_line(connection):
    return connection.readline().decode("ascii", "ignore").strip()


def wait_for_line(connection, prefix, timeout_s):
    """Discard unrelated lines until prefix arrives or the timeout expires."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        line = _read_line(connection)
        if line.startswith(prefix):
            return line
    raise TimeoutError(
        f"Arduino did not send '{prefix}' within {timeout_s:.0f} s. "
        "Check that the v2 Arduino sketch is running."
    )


def _parse_rgb(line):
    parts = line.split()
    if len(parts) != 4 or parts[0] != "RGB":
        raise ValueError(f"Invalid Arduino colour response: {line!r}")
    try:
        return [int(value) for value in parts[1:]]
    except ValueError as exc:
        raise ValueError(f"Invalid Arduino colour response: {line!r}") from exc


def run_recipe(connection, recipe_ms):
    """Run red, blue, green and unused pump times, then wait for DONE."""
    recipe = [int(round(value)) for value in recipe_ms]
    if len(recipe) != 4:
        raise ValueError("A recipe needs four pump times")
    if any(value < 0 for value in recipe):
        raise ValueError("Pump times cannot be negative")

    _drain_input(connection)
    pump_times = " ".join(str(value) for value in recipe)
    connection.write(f"RUN {pump_times}\n".encode("ascii"))
    wait_for_line(connection, "DONE", sum(recipe) / 1000 + 5)


def flush_pumps(connection):
    run_recipe(connection, FLUSH_MS)


def calibrate_sensor(connection):
    """Calibrate with the white reference already in place."""
    _drain_input(connection)
    connection.write(b"CAL\n")
    wait_for_line(connection, "CAL DONE", 10)


def read_rgb(connection):
    """Read the sample currently in the sensor."""
    _drain_input(connection)
    connection.write(b"GO\n")
    return _parse_rgb(wait_for_line(connection, "RGB ", 10))


def measure_reference(connection, samples=5):
    """Return repeated RGB readings of the reference sample."""
    samples = int(samples)
    if samples < 1:
        raise ValueError("At least one reference sample is required")
    return [read_rgb(connection) for _ in range(samples)]
