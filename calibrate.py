import requests
import time
import sys
import os
import signal

SERVER = "http://localhost:8000"

# ── Mode tiers — unlock progressively ────────────────────────────
TIERS = [
    {
        "name": "Core States",
        "min_samples": 0,  # Always available
        "modes": [
            {
                "label": "Relaxed",
                "instruction": "Close your eyes. Breathe slowly.\nClear your mind. Think of nothing.",
                "color": "\033[96m",
            },
            {
                "label": "Focused",
                "instruction": "Solve mentally:\n  15 x 23 = ?\n  8 x 17 = ?\n  34 x 12 = ?\n  27 x 16 = ?\n\nKeep your mind sharp.",
                "color": "\033[95m",
            },
        ],
    },
    {
        "name": "Emotional States",
        "min_samples": 50,  # Unlock when core modes have 50+ each
        "modes": [
            {
                "label": "Positive",
                "instruction": "Think of something that makes you genuinely happy.\nA memory, a person, an achievement.\nLet the good feeling spread.",
                "color": "\033[93m",
            },
            {
                "label": "Negative",
                "instruction": "Think of something mildly frustrating.\nAnnoying traffic, a rude comment, a small injustice.\nFeel the irritation.",
                "color": "\033[91m",
            },
        ],
    },
    {
        "name": "Advanced States",
        "min_samples": 50,
        "modes": [
            {
                "label": "Calm",
                "instruction": "Sit quietly. Focus on the present moment.\nNo thoughts, no expectations.\nJust being here, now.",
                "color": "\033[92m",
            },
            {
                "label": "Stressed",
                "instruction": "Think of a deadline approaching.\nSomething urgent you're behind on.\nFeel the pressure building.",
                "color": "\033[91m",
            },
        ],
    },
]

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

# ── Global state for Ctrl+C handling ─────────────────────────────
recording = False


def clear():
    os.system("cls" if os.name == "nt" else "clear")


def print_header():
    print(f"""
{BOLD}{'=' * 60}
  NeuroSense — EEG Calibration
{'=' * 60}{RESET}
""")


def check_server():
    try:
        r = requests.get(f"{SERVER}/status", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


def set_label(emotion):
    try:
        requests.post(f"{SERVER}/set_label/{emotion}", timeout=3)
    except Exception:
        pass


def get_status():
    try:
        r = requests.get(f"{SERVER}/status", timeout=3)
        return r.json()
    except Exception:
        return {"sample_counts": {}, "valid_labels": []}


def get_unlocked_modes(sample_counts):
    """Return list of modes available based on current sample counts."""
    unlocked = []
    for tier in TIERS:
        # Check if this tier is unlocked
        if tier["min_samples"] > 0:
            # Need all previous tier modes to have min_samples
            all_met = True
            for mode in unlocked:
                label = mode["label"]
                if sample_counts.get(label, 0) < tier["min_samples"]:
                    all_met = False
                    break
            if not all_met:
                break
        unlocked.extend(tier["modes"])
    return unlocked


def sigint_handler(sig, frame):
    """Handle Ctrl+C — stop recording gracefully."""
    global recording
    if recording:
        recording = False


def record_session(mode):
    """Record data for a mode until Ctrl+C."""
    global recording

    clear()
    print_header()

    color = mode["color"]
    label = mode["label"]

    print(f"""{color}{BOLD}  MODE: {label.upper()}{RESET}

{color}{mode["instruction"]}{RESET}

  {DIM}Press ENTER to start recording...{RESET}
""")
    input()

    set_label(label)
    recording = True

    clear()
    print_header()
    print(f"  {color}{BOLD}Recording {label}...{RESET}")
    print(f"  {DIM}Press Ctrl+C when done{RESET}\n")

    start_time = time.time()

    try:
        while recording:
            elapsed = int(time.time() - start_time)
            mins, secs = divmod(elapsed, 60)
            timer = f"{mins:02d}:{secs:02d}"
            sys.stdout.write(
                f"\r  {color}● {label}{RESET} — "
                f"{BOLD}{timer}{RESET}  "
            )
            sys.stdout.flush()
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass

    # Stop recording
    set_label("unknown")
    recording = False
    elapsed = int(time.time() - start_time)

    # Get updated counts
    status = get_status()
    n = status.get("sample_counts", {}).get(label, 0)

    print(f"\n\n  {color}Done!{RESET} Recorded {BOLD}{elapsed}s{RESET}")
    print(f"  {DIM}Total samples for {label}: {n}{RESET}")
    print(f"\n  {DIM}Returning to menu in 2s...{RESET}")
    time.sleep(2)


def show_menu():
    """Display the calibration menu and let user pick a mode."""
    clear()
    print_header()

    status = get_status()
    sample_counts = status.get("sample_counts", {})
    unlocked = get_unlocked_modes(sample_counts)

    # Show tier status
    print(f"  {BOLD}Available Modes:{RESET}\n")

    for i, mode in enumerate(unlocked, 1):
        color = mode["color"]
        label = mode["label"]
        n = sample_counts.get(label, 0)
        bar_len = min(n // 3, 20)
        bar = "█" * bar_len + "░" * (20 - bar_len)
        print(f"    {color}{BOLD}{i}.{RESET} {color}{label:12s}{RESET}  "
              f"{n:5d} samples  {DIM}{bar}{RESET}")

    # Show locked tiers
    for tier in TIERS:
        tier_modes_locked = [m for m in tier["modes"] if m not in unlocked]
        if tier_modes_locked and tier["min_samples"] > 0:
            print(f"\n    {DIM}🔒 {tier['name']} — "
                  f"collect {tier['min_samples']}+ samples on each mode above to unlock{RESET}")

    total = sum(sample_counts.get(m["label"], 0) for m in unlocked)
    print(f"\n    {BOLD}Total:{RESET}  {total:5d} samples")

    print(f"""
  {BOLD}Commands:{RESET}
    {BOLD}1-{len(unlocked)}{RESET}  Select a mode to record
    {BOLD}s{RESET}    Show detailed status
    {BOLD}q{RESET}    Quit
""")

    return unlocked, sample_counts


def show_detail_status():
    """Show detailed sample counts and stats."""
    clear()
    print_header()

    status = get_status()
    sample_counts = status.get("sample_counts", {})
    unlocked = get_unlocked_modes(sample_counts)

    print(f"  {BOLD}Detailed Status:{RESET}\n")
    print(f"    {'Label':14s} {'Samples':>8s}  {'Status':>10s}")
    print(f"    {'─' * 14} {'─' * 8}  {'─' * 10}")

    for mode in unlocked:
        label = mode["label"]
        n = sample_counts.get(label, 0)
        if n == 0:
            status_str = f"\033[91mNo data{RESET}"
        elif n < 30:
            status_str = f"\033[93mToo few{RESET}"
        elif n < 100:
            status_str = f"\033[93mOK{RESET}"
        else:
            status_str = f"\033[92mGood{RESET}"
        print(f"    {label:14s} {n:8d}  {status_str}")

    # Show locked tiers
    for tier in TIERS:
        tier_locked = [m for m in tier["modes"] if m not in unlocked]
        if tier_locked and tier["min_samples"] > 0:
            labels_needed = [m["label"] for m in tier_locked]
            print(f"\n    {DIM}🔒 {tier['name']}: {', '.join(labels_needed)} "
                  f"(unlock: {tier['min_samples']}+ samples on previous modes){RESET}")

    total = sum(sample_counts.values())
    print(f"\n    {BOLD}Total:{RESET}  {total} samples")
    print(f"\n  {DIM}Press ENTER to return...{RESET}")
    input()


def main():
    # Only handle Ctrl+C during recording — not at menu/input prompts
    signal.signal(signal.SIGINT, sigint_handler)

    print_header()

    if not check_server():
        print(f"""  {BOLD}ERROR: Server is not running!{RESET}

  Start the server first:

    {BOLD}python -m uvicorn server:app --reload --port 8000 --host 0.0.0.0{RESET}

  Then run this again:  {BOLD}python calibrate.py{RESET}
""")
        return

    print(f"  {BOLD}Server:{RESET} Connected\n")
    time.sleep(1)

    while True:
        unlocked, sample_counts = show_menu()

        choice = input(f"  {BOLD}Pick a mode (or q):{RESET} ").strip().lower()

        if choice == "q":
            clear()
            print_header()
            print(f"  {DIM}Calibration ended.{RESET}\n")
            # Show final summary
            print(f"  {BOLD}Final sample counts:{RESET}\n")
            for mode in unlocked:
                label = mode["label"]
                n = sample_counts.get(label, 0)
                print(f"    {label:14s}  {n:5d}")
            total = sum(sample_counts.values())
            print(f"\n    {BOLD}{'Total':14s}  {total:5d}")
            print(f"\n  {DIM}Next: python train.py{RESET}\n")
            break

        if choice == "s":
            show_detail_status()
            continue

        try:
            idx = int(choice) - 1
            if 0 <= idx < len(unlocked):
                record_session(unlocked[idx])
            else:
                print(f"  {DIM}Invalid choice.{RESET}")
                time.sleep(1)
        except ValueError:
            print(f"  {DIM}Enter a number, 's', or 'q'.{RESET}")
            time.sleep(1)


if __name__ == "__main__":
    main()
