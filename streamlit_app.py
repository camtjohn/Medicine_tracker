from __future__ import annotations

from datetime import date
from pathlib import Path

import streamlit as st

from dog_medicine_tracker import (
    DEFAULT_STATE_FILE,
    MEDICINE_MENU_ORDER,
    TrackerError,
    append_event,
    calc_on_hand_as_of,
    calculate_status_rows,
    fmt_qty,
    load_state,
    save_state,
)


st.set_page_config(page_title="Lotus Medicine Tracker", page_icon="🐶", layout="wide")


def load_app_state(state_path: Path):
    try:
        return load_state(state_path)
    except TrackerError as exc:
        st.error(f"Could not load state: {exc}")
        st.stop()


def status_table(state: dict, as_of: date, days_to_plan: int):
    rows, _target_days = calculate_status_rows(state, as_of)
    data = []
    for row in rows:
        order_for_plan = max(0.0, (days_to_plan * row.daily_usage) - row.on_hand)
        data.append(
            {
                "Medicine": row.name,
                "On Hand": float(f"{row.on_hand:.3f}"),
                "Days Left": float(f"{row.days_left:.3f}"),
                "Runout Date": row.runout_date.isoformat(),
                "Order Align": float(f"{row.order_to_align:.3f}"),
                f"Order {days_to_plan}d": float(f"{order_for_plan:.3f}"),
            }
        )

    st.dataframe(data, use_container_width=True)


def prescription_table(state: dict):
    data = []
    for med_name in MEDICINE_MENU_ORDER:
        med_cfg = state["medicines"][med_name]
        pills_per_session = float(med_cfg["dose_per_administration"])
        mg_per_pill = float(med_cfg["mg_per_pill"])
        data.append(
            {
                "Medicine": med_name,
                "mg/pill": mg_per_pill,
                "Pills/session": pills_per_session,
            }
        )

    st.dataframe(data, use_container_width=True)


def recent_events_table(state: dict, limit: int = 25):
    events = []
    for med_name, med_cfg in state["medicines"].items():
        for ev in med_cfg.get("events", []):
            events.append(
                {
                    "date": ev["date"],
                    "medicine": med_name,
                    "quantity": float(ev["quantity"]),
                    "reason": ev.get("reason", ""),
                }
            )
    events.sort(key=lambda e: e["date"], reverse=True)
    st.dataframe(events[:limit], use_container_width=True)


def add_restock(state_path: Path):
    st.subheader("Add Restock")
    with st.form("restock_form"):
        med_name = st.selectbox("Medicine", MEDICINE_MENU_ORDER)
        quantity = st.number_input("Quantity to add", min_value=1, value=1, step=1)
        event_date = st.date_input("Restock date", value=date.today())
        submitted = st.form_submit_button("Save Restock")

    if submitted:
        state = load_app_state(state_path)
        append_event(state, med_name, event_date, float(quantity), reason="restock")
        save_state(state_path, state)
        on_hand = calc_on_hand_as_of(state, med_name, event_date)
        st.success(
            f"Saved restock: {med_name} +{fmt_qty(quantity)} on {event_date.isoformat()} (on-hand: {fmt_qty(on_hand)})"
        )


def set_exact_on_hand(state_path: Path):
    st.subheader("Set Exact On-Hand")
    state = load_app_state(state_path)
    med_name = st.selectbox("Medicine", MEDICINE_MENU_ORDER, key="set_on_hand_medicine")
    step_size = float(state["medicines"][med_name]["dose_per_administration"])
    st.caption(f"Increment step for {med_name}: {fmt_qty(step_size)}")
    target_qty = st.number_input("Target on-hand", min_value=0.0, step=step_size)
    as_of = st.date_input("Adjustment date", value=date.today(), key="set_on_hand_date")

    if st.button("Apply Adjustment", key="set_on_hand_submit"):
        state = load_app_state(state_path)
        current = calc_on_hand_as_of(state, med_name, as_of)
        delta = float(target_qty) - current
        append_event(state, med_name, as_of, delta, reason="manual_set_on_hand")
        save_state(state_path, state)
        st.success(
            f"Set {med_name} to {fmt_qty(target_qty)} on {as_of.isoformat()} (applied delta: {fmt_qty(delta)})"
        )


def main():
    st.title("Lotus Medicine Tracker")

    state_path = Path(DEFAULT_STATE_FILE).expanduser()
    state = load_app_state(state_path)

    if "days_to_plan" not in st.session_state:
        st.session_state.days_to_plan = 30

    left, right = st.columns([2, 1])

    with left:
        st.subheader("Status")
        asof_col, control_spacer, order_control = st.columns([3, 2, 2])
        with asof_col:
            as_of = st.date_input("As-of date", value=date.today(), key="status_date")
        with order_control:
            st.number_input(
                "Order days",
                min_value=1,
                step=1,
                key="days_to_plan",
                label_visibility="collapsed",
                help="Days used for the Order Nd column",
            )

        status_table(state, as_of, int(st.session_state.days_to_plan))

    with right:
        st.subheader("Recent Events")
        recent_events_table(state)

    st.divider()

    c1, c2 = st.columns(2)
    with c1:
        add_restock(state_path)
    with c2:
        set_exact_on_hand(state_path)

    st.divider()

    st.subheader("Prescription Details")
    prescription_table(state)

    st.subheader("Quick Order Links")
    st.markdown("- [Vetmedin (Chewy)](https://www.chewy.com/vetmedin-pimobendan-chewable-tablets/dp/173263)")
    st.markdown("- [Enalapril (Chewy)](https://www.chewy.com/enalapril-maleate-generic-tablets/dp/173490)")
    st.markdown("- [Furosemide (Chewy)](https://www.chewy.com/furosemide-generic-tablets-dogs-cats/dp/926478)")
    st.markdown("- [Sildenafil (Chewy)](https://www.chewy.com/sildenafil-generic-tablets/dp/379017)")


if __name__ == "__main__":
    main()