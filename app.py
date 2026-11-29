"""Streamlit interface using the new Arduino hardware-backed session.

Run from the alab_pro_git directory with:

    uv run --with streamlit --with numpy --with matplotlib streamlit run app.py

Check "Simulate hardware" to try the complete workflow without an Arduino.
"""

import base64
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import streamlit as st

from lab_session import LabSession

st.set_page_config(page_title="Colour Lab", layout="wide")

ACTION_ERRORS = (RuntimeError, TimeoutError, OSError, ValueError)


def _rgb_channels(rgb):
    return tuple(
        max(0, min(255, round(float(channel)))) for channel in rgb[:3]
    )


def rgb_swatch(rgb):
    """Small HTML colour square for target and measurement readouts."""
    red, green, blue = _rgb_channels(rgb)
    return (
        '<span style="display:inline-block;width:24px;height:24px;'
        'border:1px solid #777;border-radius:4px;vertical-align:middle;'
        f'margin-right:8px;background:rgb({red},{green},{blue})"></span>'
    )


def rgb_swatch_uri(rgb):
    """Small RGB square encoded for Streamlit's dataframe image column."""
    red, green, blue = _rgb_channels(rgb)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24">'
        f'<rect x="1" y="1" width="22" height="22" rx="4" '
        f'fill="rgb({red},{green},{blue})" stroke="#777"/>'
        '</svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(
        svg.encode("ascii")
    ).decode("ascii")


def recipe_text(recipe):
    return (
        f"red **{recipe[0]} ms**, blue **{recipe[1]} ms**, "
        f"green **{recipe[2]} ms**"
    )


def _triangle_coordinates(recipe_ms, total_ms):
    """Map red/blue/green pump times to an equilateral triangle."""
    red_fraction = float(recipe_ms[0]) / total_ms
    green_fraction = float(recipe_ms[2]) / total_ms
    return (
        green_fraction + 0.5 * red_fraction,
        (np.sqrt(3) / 2) * red_fraction,
    )


def model_figure(lab, view):
    """Prediction and uncertainty on the red/blue/green recipe triangle."""
    total = lab.total_ms
    triangle_height = np.sqrt(3) / 2
    panels = (
        ("Predicted score (higher is better)", view["prediction"], "viridis"),
        ("Model uncertainty", view["uncertainty"], "magma"),
    )

    times = np.arange(0, total + 1, lab.step_ms)
    red_grid, blue_grid = np.meshgrid(times, times, indexing="ij")
    green_grid = total - red_grid - blue_grid
    valid = green_grid >= 0
    recipes = np.column_stack(
        (red_grid[valid], blue_grid[valid], green_grid[valid])
    )
    points = np.asarray([_triangle_coordinates(recipe, total) for recipe in recipes])
    measured_points = [
        _triangle_coordinates(entry["recipe_ms"], total) for entry in lab.history()
    ]
    suggestion_point = _triangle_coordinates(view["suggestion"], total)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5), constrained_layout=True)
    for ax, (title, values, cmap) in zip(axes, panels):
        image = ax.tripcolor(
            points[:, 0], points[:, 1], np.asarray(values)[valid],
            shading="gouraud", cmap=cmap,
        )
        fig.colorbar(image, ax=ax)
        ax.set_title(title)

        ax.plot([0.5, 0, 1, 0.5], [triangle_height, 0, 0, triangle_height],
                color="black", linewidth=1)
        ax.scatter([0.5, 0, 1], [triangle_height, 0, 0],
                   c=["red", "blue", "green"], s=55, zorder=5)
        ax.text(0.5, triangle_height + 0.04, "Red", color="red", ha="center")
        ax.text(0, -0.06, "Blue", color="blue", ha="center")
        ax.text(1, -0.06, "Green", color="green", ha="center")

        measured_x = [point[0] for point in measured_points]
        measured_y = [point[1] for point in measured_points]
        ax.scatter(
            measured_x, measured_y,
            marker="x", s=65, linewidths=3.0, c="black", label="Measured",
        )
        ax.scatter(
            measured_x, measured_y,
            marker="x", s=65, linewidths=1.2, c="white",
        )
        ax.scatter(
            [suggestion_point[0]], [suggestion_point[1]],
            marker="*", s=260, c="red", edgecolors="white",
            linewidths=1.0, label="Next suggestion",
        )
        ax.legend(loc="upper right", fontsize=8)
        ax.set_aspect("equal")
        ax.set_xlim(-0.12, 1.12)
        ax.set_ylim(-0.12, triangle_height + 0.12)
        ax.axis("off")

    return fig


def main():
    if "lab" not in st.session_state:
        st.session_state.lab = LabSession(simulate=False)
    lab = st.session_state.lab

    st.sidebar.header("Setup")
    simulate = st.sidebar.checkbox(
        "Simulate hardware",
        value=lab.simulate,
        help="Use a smooth fake colour response and no serial connection.",
    )
    if simulate != lab.simulate:
        lab.disconnect()
        lab = LabSession(simulate=simulate)
        st.session_state.lab = lab

    selected_port = None
    ports = [] if lab.simulate else LabSession.available_ports()
    if not lab.simulate:
        labels = [port["label"] for port in ports]
        if labels:
            index = st.sidebar.selectbox(
                "Arduino port",
                range(len(ports)),
                format_func=lambda i: labels[i],
                disabled=lab.connected,
            )
            selected_port = ports[index]["device"]
        else:
            st.sidebar.warning("No serial ports found")

    connect_disabled = lab.connected or (not lab.simulate and selected_port is None)
    if st.sidebar.button("Connect", disabled=connect_disabled):
        try:
            message = lab.connect(selected_port)
            st.session_state.notice = message
            st.rerun()
        except ACTION_ERRORS as exc:
            st.sidebar.error(str(exc))
    if st.sidebar.button("Disconnect", disabled=not lab.connected):
        lab.disconnect()
        st.session_state.notice = "Disconnected"
        st.rerun()

    status = "Connected" if lab.connected else "Not connected"
    st.sidebar.caption(f"{status}: {lab.port or '—'}")

    st.sidebar.header("Initialise")
    st.sidebar.caption("Put the pump lines in the flush container first.")
    if st.sidebar.button("Flush pumps", disabled=not lab.connected):
        try:
            with st.spinner("Flushing pumps..."):
                message = lab.flush()
            st.session_state.notice = message
            st.rerun()
        except ACTION_ERRORS as exc:
            st.sidebar.error(str(exc))

    st.sidebar.caption("Put the white calibration reference in place first.")
    if st.sidebar.button("Calibrate sensor", disabled=not lab.connected):
        try:
            with st.spinner("Calibrating sensor..."):
                message = lab.calibrate()
            st.session_state.notice = message
            st.rerun()
        except ACTION_ERRORS as exc:
            st.sidebar.error(str(exc))

    st.sidebar.header("Target colour")
    samples = st.sidebar.number_input(
        "Reference samples", min_value=2, max_value=20, value=5, step=1
    )
    st.sidebar.caption("Place the reference sample before measuring it.")
    if st.sidebar.button("Measure target", disabled=not lab.connected):
        try:
            with st.spinner(f"Taking {samples} reference readings..."):
                result = lab.measure_reference(samples)
            st.session_state.notice = "Target saved"
            st.sidebar.markdown(
                rgb_swatch(result["rgb"]) + f"Reference RGB: {tuple(result['rgb'])}",
                unsafe_allow_html=True,
            )
            st.rerun()
        except ACTION_ERRORS as exc:
            st.sidebar.error(str(exc))

    st.title("Autonomous Colour Lab")
    notice = st.session_state.pop("notice", None)
    if notice:
        st.success(notice)

    st.caption(
        f"Data: `{lab.data_csv}` · Grid: {lab.step_ms} ms steps, "
        f"{lab.total_ms} ms total"
    )
    if lab.target_rgb is not None:
        target = [round(value, 1) for value in lab.target_rgb]
        std = lab.target.get("per_channel_std") if lab.target else None
        detail = f" · repeatability {[round(value, 1) for value in std]}" if std else ""
        st.markdown(
            rgb_swatch(target) + f"**Target RGB:** {target}{detail}",
            unsafe_allow_html=True,
        )
    else:
        st.warning("No target colour. Connect and use Measure target first.")

    if lab.target_rgb is None:
        st.info("The model becomes available after a target colour is measured.")
        return

    try:
        with st.spinner("Updating model..."):
            view = lab.model_view()
    except RuntimeError as exc:
        st.error(str(exc))
        return

    st.pyplot(model_figure(lab, view), width="stretch")
    st.caption(
        "Each triangle shows every valid red/blue/green recipe, with 3000 ms "
        "total pumping time. Each corner uses only its named colour. "
        "White crosses: measured recipes. Red star: acquisition suggestion."
    )

    suggested = view["suggestion"]
    st.subheader("Next experiment")
    st.write("Model suggests " + recipe_text(suggested))
    st.caption(
        f"Model's best predicted recipe: {view['predicted_recipe'][:3]} ms "
        f"(score {view['predicted_score']:.1f}). "
        "Score is minus RGB distance, so higher is better."
    )

    busy = not lab.connected or lab.pending_recipe is not None
    if st.button("Pump suggested recipe", disabled=busy):
        try:
            with st.spinner("Pumping suggested recipe..."):
                lab.pump(suggested)
            st.session_state.notice = "Pumping done. Place the cuvette, then Measure."
            st.rerun()
        except ACTION_ERRORS as exc:
            st.error(str(exc))

    st.markdown("**Or choose another recipe**")
    column_red, column_blue, column_green = st.columns(3)
    with column_red:
        red_ms = st.number_input(
            "Red pump (ms)", min_value=0, max_value=lab.total_ms,
            value=suggested[0], step=lab.step_ms,
        )
    with column_blue:
        blue_ms = st.number_input(
            "Blue pump (ms)", min_value=0, max_value=lab.total_ms,
            value=suggested[1], step=lab.step_ms,
        )
    with column_green:
        green_ms = lab.total_ms - red_ms - blue_ms
        st.metric("Green derived (ms)", green_ms)

    manual_valid = red_ms + blue_ms <= lab.total_ms
    if not manual_valid:
        st.error("Red + blue exceeds total pumping time; reduce a pump time.")
    if st.button("Pump manual recipe", disabled=busy or not manual_valid):
        try:
            with st.spinner("Pumping manual recipe..."):
                lab.pump(LabSession.recipe_from_times(red_ms, blue_ms))
            st.session_state.notice = "Pumping done. Place the cuvette, then Measure."
            st.rerun()
        except ACTION_ERRORS as exc:
            st.error(str(exc))

    if lab.pending_recipe is not None:
        st.info(
            "Pending recipe: " + recipe_text(lab.pending_recipe) +
            ". Place the cuvette now, then measure."
        )
        if st.button("Measure pending sample"):
            try:
                with st.spinner("Reading colour..."):
                    result = lab.measure()
                st.session_state.notice = (
                    f"Measured RGB {tuple(result['rgb'])}; "
                    f"score {result['score']:.1f}"
                )
                st.rerun()
            except ACTION_ERRORS as exc:
                st.error(str(exc))

    if lab.last_result is not None:
        result = lab.last_result
        st.subheader("Last result")
        st.markdown(
            rgb_swatch(result["rgb"])
            + f"RGB **{result['rgb']}** · score **{result['score']:.1f}** · "
            + recipe_text(result["recipe"]),
            unsafe_allow_html=True,
        )

    st.subheader(f"History ({len(lab.history())} measurements)")
    rows = [
        {
            "Colour": rgb_swatch_uri(entry["rgb"]),
            "Measurement": len(lab.history()) - index,
            "Red (ms)": entry["recipe_ms"][0],
            "Blue (ms)": entry["recipe_ms"][1],
            "Green (ms)": entry["recipe_ms"][2],
            "Measured RGB": tuple(entry["rgb"]),
            "Score": round(entry["score"], 1),
        }
        for index, entry in enumerate(reversed(lab.history()))
    ]
    if rows:
        st.dataframe(
            pd.DataFrame(rows),
            width="stretch",
            hide_index=True,
            column_config={
                "Colour": st.column_config.ImageColumn("Colour", width="small"),
            },
        )
    else:
        st.write("No measured experiments yet.")
    if lab.history_skipped:
        st.caption(
            f"{lab.history_skipped} old CSV row(s) were skipped because they "
            "do not match the 3-pump fixed-total recipe."
        )


main()
