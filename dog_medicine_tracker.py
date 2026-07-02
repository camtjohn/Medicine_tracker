from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple


DEFAULT_STATE_FILE = "dog_medicine_state.json"
DEFAULT_BASELINE_DATE = "2026-04-18"
MEDICINE_MENU_ORDER = ["Sildenafil", "Vetmedin", "Furosemide", "Enalapril"]


MEDICINE_ALIASES = {
    "sildenafil": "Sildenafil",
    "vetmedin": "Vetmedin",
    "furosemide": "Furosemide",
    "enalapril": "Enalapril",
    "enalipril": "Enalapril",
}


DEFAULT_MEDICINES: Dict[str, Dict[str, float]] = {
    "Sildenafil": {
        "dose_per_administration": 0.25,
        "doses_per_day": 2.0,
        "baseline_on_hand": 24.0,
        "mg_per_pill": 20.0,
    },
    "Vetmedin": {
        "dose_per_administration": 0.5,
        "doses_per_day": 2.0,
        "baseline_on_hand": 4.5,
        "mg_per_pill": 1.25,
    },
    "Furosemide": {
        "dose_per_administration": 1.0,
        "doses_per_day": 2.0,
        "baseline_on_hand": 38.0,
        "mg_per_pill": 12.5,
    },
    "Enalapril": {
        "dose_per_administration": 0.5,
        "doses_per_day": 2.0,
        "baseline_on_hand": 8.0,
        "mg_per_pill": 2.5,
    },
}


class TrackerError(RuntimeError):
    pass


@dataclass
class MedicineStatus:
    name: str
    on_hand: float
    daily_usage: float
    days_left: float
    runout_date: date
    order_to_align: float
    order_for_30_days: float


def parse_iso_date(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid date '{value}'. Use YYYY-MM-DD.") from exc


def normalize_medicine_name(name: str) -> str:
    normalized = MEDICINE_ALIASES.get(name.strip().lower())
    if not normalized:
        valid = ", ".join(sorted(DEFAULT_MEDICINES.keys()))
        raise TrackerError(f"Unknown medicine '{name}'. Valid names: {valid}")
    return normalized


def build_default_state() -> Dict[str, Any]:
    medicines: Dict[str, Dict[str, Any]] = {}
    for med_name, cfg in DEFAULT_MEDICINES.items():
        medicines[med_name] = {
            "dose_per_administration": float(cfg["dose_per_administration"]),
            "doses_per_day": float(cfg["doses_per_day"]),
            "baseline_on_hand": float(cfg["baseline_on_hand"]),
            "mg_per_pill": float(cfg["mg_per_pill"]),
            "events": [],
        }

    return {
        "version": 1,
        "baseline_date": DEFAULT_BASELINE_DATE,
        "medicines": medicines,
    }


def load_state(path: Path) -> Dict[str, Any]:
    if not path.exists():
        state = build_default_state()
        save_state(path, state)
        return state

    try:
        with path.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
    except json.JSONDecodeError as exc:
        raise TrackerError(f"State file is not valid JSON: {path}") from exc

    if "baseline_date" not in state or "medicines" not in state:
        raise TrackerError("State file is missing required keys: baseline_date, medicines")

    for med_name, med_cfg in state["medicines"].items():
        if "mg_per_pill" not in med_cfg and med_name in DEFAULT_MEDICINES:
            med_cfg["mg_per_pill"] = float(DEFAULT_MEDICINES[med_name]["mg_per_pill"])

    return state


def save_state(path: Path, state: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.write("\n")


def get_daily_usage(med_cfg: Dict[str, Any]) -> float:
    return float(med_cfg["dose_per_administration"]) * float(med_cfg["doses_per_day"])


def calc_on_hand_as_of(state: Dict[str, Any], med_name: str, as_of: date) -> float:
    baseline = parse_iso_date(str(state["baseline_date"]))
    if as_of < baseline:
        raise TrackerError(f"As-of date {as_of.isoformat()} is before baseline {baseline.isoformat()}")

    med_cfg = state["medicines"][med_name]
    baseline_on_hand = float(med_cfg["baseline_on_hand"])
    daily_usage = get_daily_usage(med_cfg)

    days_elapsed = (as_of - baseline).days
    consumed = daily_usage * days_elapsed

    adjustments = 0.0
    for event in med_cfg.get("events", []):
        event_date = parse_iso_date(str(event["date"]))
        if event_date <= as_of:
            adjustments += float(event["quantity"])

    on_hand = baseline_on_hand + adjustments - consumed
    return max(0.0, on_hand)


def append_event(state: Dict[str, Any], med_name: str, event_date: date, quantity: float, reason: str) -> None:
    med_cfg = state["medicines"][med_name]
    med_cfg.setdefault("events", []).append(
        {
            "date": event_date.isoformat(),
            "quantity": float(quantity),
            "reason": reason,
        }
    )


def calculate_status_rows(state: Dict[str, Any], as_of: date) -> Tuple[List[MedicineStatus], float]:
    rows: List[MedicineStatus] = []
    target_days = 0.0

    for med_name in sorted(state["medicines"].keys()):
        med_cfg = state["medicines"][med_name]
        daily_usage = get_daily_usage(med_cfg)
        on_hand = calc_on_hand_as_of(state, med_name, as_of)
        days_left = on_hand / daily_usage if daily_usage > 0 else math.inf
        target_days = max(target_days, days_left)

        rows.append(
            MedicineStatus(
                name=med_name,
                on_hand=on_hand,
                daily_usage=daily_usage,
                days_left=days_left,
                runout_date=as_of + timedelta_days(days_left),
                order_to_align=0.0,
                order_for_30_days=0.0,
            )
        )

    for row in rows:
        align_required = target_days * row.daily_usage
        row.order_to_align = max(0.0, align_required - row.on_hand)

        thirty_day_required = 30.0 * row.daily_usage
        row.order_for_30_days = max(0.0, thirty_day_required - row.on_hand)

    return rows, target_days


def timedelta_days(days: float):
    from datetime import timedelta

    return timedelta(days=days)


def fmt_qty(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def print_status(state: Dict[str, Any], as_of: date) -> None:
    rows, target_days = calculate_status_rows(state, as_of)

    print(f"As of: {as_of.isoformat()}")
    print(f"Baseline date: {state['baseline_date']}")
    print("")

    header = (
        f"{'Medicine':<12} {'On Hand':>9} {'Days Left':>10} "
        f"{'Runout Date':>12} {'Order Align':>11} {'Order 30d':>10}"
    )
    print(header)
    print("-" * len(header))

    for row in rows:
        print(
            f"{row.name:<12} {fmt_qty(row.on_hand):>9} {fmt_qty(row.days_left):>10} "
            f"{row.runout_date.isoformat():>12} {fmt_qty(row.order_to_align):>11} {fmt_qty(row.order_for_30_days):>10}"
        )


def print_prescription_details(state: Dict[str, Any], days: int | None = None) -> None:
    print("Prescription details")
    print("")

    header = (
        f"{'Medicine':<12} {'mg/pill':>8} {'Pills/session':>14} {'Sessions/day':>12} {'Pills/day':>10}"
    )
    print(header)
    print("-" * len(header))

    for med_name in MEDICINE_MENU_ORDER:
        med_cfg = state["medicines"][med_name]
        pills_per_session = float(med_cfg["dose_per_administration"])
        sessions_per_day = float(med_cfg["doses_per_day"])
        pills_per_day = pills_per_session * sessions_per_day
        mg_per_pill = float(med_cfg["mg_per_pill"])

        print(
            f"{med_name:<12} {fmt_qty(mg_per_pill):>8} {fmt_qty(pills_per_session):>14} {fmt_qty(sessions_per_day):>12} {fmt_qty(pills_per_day):>10}"
        )

    if days is None:
        return

    print("")
    print(f"Pills needed for {days} days")
    print("")
    needs_header = f"{'Medicine':<12} {'Pills Needed':>12}"
    print(needs_header)
    print("-" * len(needs_header))

    for med_name in MEDICINE_MENU_ORDER:
        med_cfg = state["medicines"][med_name]
        pills_needed = float(med_cfg["dose_per_administration"]) * float(med_cfg["doses_per_day"]) * days
        print(f"{med_name:<12} {fmt_qty(pills_needed):>12}")


def prompt_date(prompt: str, default_value: date) -> date:
    raw = input(f"{prompt} [{default_value.isoformat()}]: ").strip()
    if not raw:
        return default_value
    return parse_iso_date(raw)


def prompt_medicine(prompt: str) -> str:
    raw = input(prompt).strip()
    return normalize_medicine_name(raw)


def prompt_medicine_by_number(allow_exit: bool = False) -> str | None:
    print("Select medicine:")
    for index, med_name in enumerate(MEDICINE_MENU_ORDER, start=1):
        print(f"{index}) {med_name}")
    if allow_exit:
        print(f"{len(MEDICINE_MENU_ORDER) + 1}) Done")

    limit = len(MEDICINE_MENU_ORDER) + (1 if allow_exit else 0)
    raw = input(f"Enter medicine number [1-{limit}]: ").strip()
    try:
        idx = int(raw)
    except ValueError as exc:
        raise TrackerError(f"Invalid selection '{raw}'. Enter a number 1-{limit}.") from exc

    if idx < 1 or idx > limit:
        raise TrackerError(f"Invalid selection '{raw}'. Enter a number 1-{limit}.")

    if allow_exit and idx == len(MEDICINE_MENU_ORDER) + 1:
        return None

    return MEDICINE_MENU_ORDER[idx - 1]


def prompt_float(prompt: str) -> float:
    raw = input(prompt).strip()
    try:
        return float(raw)
    except ValueError as exc:
        raise TrackerError(f"Invalid number: '{raw}'") from exc


def prompt_yes_no(prompt: str) -> bool:
    raw = input(prompt).strip().lower()
    if raw in {"y", "yes"}:
        return True
    if raw in {"n", "no"}:
        return False
    raise TrackerError("Enter yes or no.")


def prompt_days_required() -> int:
    raw = input("Number of days: ").strip()

    try:
        days = int(raw)
    except ValueError as exc:
        raise TrackerError(f"Invalid number of days: '{raw}'") from exc

    if days <= 0:
        raise TrackerError("Number of days must be > 0")

    return days


def cmd_menu(path: Path) -> None:
    print("Dog Medicine Tracker Menu")
    print(f"State file: {path}")

    while True:
        print("")
        print("1) Show status")
        print("2) Add restock")
        print("3) Set exact on-hand")
        print("4) Show prescription details")
        print("5) Exit")

        choice = input("Choose option: ").strip()

        try:
            if choice == "1":
                cmd_status(path, as_of=date.today())
            elif choice == "2":
                event_date = date.today()
                while True:
                    med_name = prompt_medicine_by_number(allow_exit=True)
                    if med_name is None:
                        break
                    quantity = prompt_float("Quantity to add: ")
                    cmd_restock(path, med_raw=med_name, quantity=quantity, event_date=event_date)
            elif choice == "3":
                med_name = prompt_medicine_by_number()
                quantity = prompt_float("Target on-hand: ")
                as_of = prompt_date("Adjustment date", date.today())
                cmd_set_on_hand(path, med_raw=med_name, target_quantity=quantity, as_of=as_of)
            elif choice == "4":
                state = load_state(path)
                print_prescription_details(state)
                if prompt_yes_no("Show pills needed for a number of days? [y/n]: "):
                    days = prompt_days_required()
                    print("")
                    print_prescription_details(state, days=days)
            elif choice == "5":
                print("Later Stainer")
                return
            else:
                print("Invalid choice. Enter 1, 2, 3, 4, or 5.")
        except (TrackerError, argparse.ArgumentTypeError) as exc:
            print(f"Error: {exc}")


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Dog medicine tracker (local JSON state)")
    parser.add_argument(
        "--state",
        default=DEFAULT_STATE_FILE,
        help=f"State file path (default: {DEFAULT_STATE_FILE})",
    )

    subparsers = parser.add_subparsers(dest="command")

    init_cmd = subparsers.add_parser("init", help="Initialize state file with defaults")
    init_cmd.add_argument("--force", action="store_true", help="Overwrite existing state file")

    status_cmd = subparsers.add_parser("status", help="Show inventory and order recommendations")
    status_cmd.add_argument("--date", type=parse_iso_date, default=date.today(), help="As-of date YYYY-MM-DD")

    restock_cmd = subparsers.add_parser("restock", help="Add quantity to on-hand inventory")
    restock_cmd.add_argument("medicine", help="Medicine name")
    restock_cmd.add_argument("quantity", type=float, help="Quantity added (must be > 0)")
    restock_cmd.add_argument("--date", type=parse_iso_date, default=date.today(), help="Event date YYYY-MM-DD")

    restock_batch_cmd = subparsers.add_parser("restock-batch", help="Add multiple restocks in one command")
    restock_batch_cmd.add_argument(
        "--item",
        action="append",
        required=True,
        help="Item in format Medicine=Quantity, repeat for multiple medicines",
    )
    restock_batch_cmd.add_argument("--date", type=parse_iso_date, default=date.today(), help="Event date YYYY-MM-DD")

    adjust_cmd = subparsers.add_parser("set-on-hand", help="Set exact on-hand quantity for a date")
    adjust_cmd.add_argument("medicine", help="Medicine name")
    adjust_cmd.add_argument("quantity", type=float, help="Target on-hand quantity (must be >= 0)")
    adjust_cmd.add_argument("--date", type=parse_iso_date, default=date.today(), help="Adjustment date YYYY-MM-DD")

    subparsers.add_parser("menu", help="Start interactive menu mode")

    return parser


def parse_item_arg(item: str) -> Tuple[str, float]:
    if "=" not in item:
        raise TrackerError(f"Invalid --item '{item}'. Expected Medicine=Quantity")
    med_raw, qty_raw = item.split("=", 1)
    med_name = normalize_medicine_name(med_raw)
    try:
        qty = float(qty_raw)
    except ValueError as exc:
        raise TrackerError(f"Invalid quantity in --item '{item}'") from exc
    if qty <= 0:
        raise TrackerError(f"Quantity in --item '{item}' must be > 0")
    return med_name, qty


def cmd_init(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise TrackerError(f"State file already exists: {path}. Use init --force to overwrite.")
    save_state(path, build_default_state())
    print(f"Initialized state file: {path}")


def cmd_status(path: Path, as_of: date) -> None:
    state = load_state(path)
    print_status(state, as_of)


def cmd_restock(path: Path, med_raw: str, quantity: float, event_date: date) -> None:
    if quantity <= 0:
        raise TrackerError("Restock quantity must be > 0")

    med_name = normalize_medicine_name(med_raw)
    state = load_state(path)
    append_event(state, med_name, event_date, quantity, reason="restock")
    save_state(path, state)

    on_hand = calc_on_hand_as_of(state, med_name, event_date)
    print(f"Restocked {med_name}: +{fmt_qty(quantity)} on {event_date.isoformat()}")
    print(f"{med_name} on-hand as of {event_date.isoformat()}: {fmt_qty(on_hand)}")


def cmd_restock_batch(path: Path, items: List[str], event_date: date) -> None:
    parsed = [parse_item_arg(item) for item in items]
    state = load_state(path)
    for med_name, quantity in parsed:
        append_event(state, med_name, event_date, quantity, reason="restock")
    save_state(path, state)

    print(f"Added {len(parsed)} restock events on {event_date.isoformat()}")
    for med_name, quantity in parsed:
        on_hand = calc_on_hand_as_of(state, med_name, event_date)
        print(f"- {med_name}: +{fmt_qty(quantity)} => on-hand {fmt_qty(on_hand)}")


def cmd_set_on_hand(path: Path, med_raw: str, target_quantity: float, as_of: date) -> None:
    if target_quantity < 0:
        raise TrackerError("Target on-hand quantity must be >= 0")

    med_name = normalize_medicine_name(med_raw)
    state = load_state(path)

    current = calc_on_hand_as_of(state, med_name, as_of)
    delta = target_quantity - current
    append_event(state, med_name, as_of, delta, reason="manual_set_on_hand")
    save_state(path, state)

    print(f"Set {med_name} on-hand for {as_of.isoformat()} to {fmt_qty(target_quantity)}")
    print(f"Applied adjustment event: {fmt_qty(delta)}")


def main() -> int:
    parser = create_parser()
    args = parser.parse_args()
    path = Path(args.state)

    if args.command is None:
        cmd_menu(path)
        return 0

    try:
        if args.command == "init":
            cmd_init(path, force=args.force)
        elif args.command == "status":
            cmd_status(path, as_of=args.date)
        elif args.command == "restock":
            cmd_restock(path, med_raw=args.medicine, quantity=args.quantity, event_date=args.date)
        elif args.command == "restock-batch":
            cmd_restock_batch(path, items=args.item, event_date=args.date)
        elif args.command == "set-on-hand":
            cmd_set_on_hand(path, med_raw=args.medicine, target_quantity=args.quantity, as_of=args.date)
        elif args.command == "menu":
            cmd_menu(path)
        else:
            raise TrackerError(f"Unknown command: {args.command}")
    except TrackerError as exc:
        parser.exit(2, f"Error: {exc}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
