"""
Reporting Agent - Maintains running log of optimization iterations as a table.
Optimization Goal: Minimize power consumption while meeting all specifications.
"""

from crewai import Agent, Task, Crew, Process, LLM
from pathlib import Path

from config import LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE, WORKING_DIR


# Log file path
LOG_FILE = WORKING_DIR / "optimization_log.csv"


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def clear_log():
    """Clear the optimization log file and write header."""
    header = "Iteration,Change,|Av| (dB),Rin (ohms),BW (kHz),THD (%),Swing (V),Power (mW),Decision,Reason"
    with open(LOG_FILE, 'w', encoding='utf-8') as f:
        f.write(header + "\n")


def read_log() -> str:
    """Read the current log contents."""
    if LOG_FILE.exists():
        return LOG_FILE.read_text(encoding='utf-8')
    return ""


def append_to_log(entry: str):
    """Append an entry to the log file."""
    entry = entry.replace('→', '->')
    entry = entry.replace('←', '<-')
    
    with open(LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(entry + "\n")


def create_reporting_agent():
    llm = create_llm()

    return Agent(
        role="Optimization Reporter",
        goal="Summarize optimization results with focus on power reduction",
        backstory="""You summarize circuit optimization results from CSV logs.
The primary optimization goal is MINIMUM POWER CONSUMPTION.

The CSV has columns:
Iteration, Change, |Av| (dB), Rin (ohms), BW (kHz), THD (%), Swing (V), Power (mW), Decision, Reason

Design variables that can be changed:
- Rs1, Rs2, Rs3: Source resistors (shared by multiple physical resistors)
- Rin: Input bias resistors
- Rfb, Rf: Feedback resistors
- Rload: Current mirror load resistor
- Rtail: Tail current resistor
- Rc, Cc: Compensation network
- branch1-branch7: Output stage parallel branches (disabling reduces power)

When summarizing, emphasize:
1. Power reduction achieved
2. Whether all specs were met
3. Best power consumption achieved while meeting specs

/no_think""",
        llm=llm,
        verbose=True,
        max_iter=3
    )


def log_iteration(
    iteration: int,
    change_made: str,
    av_db: float,
    rin_ohms: float,
    bw_khz: float,
    thd_percent: float,
    swing_v: float,
    power_mw: float,
    decision: str,
    reason: str
) -> str:
    """
    Log a single optimization iteration.

    Args:
        iteration: Iteration number
        change_made: What change was made (e.g., "Rs1=100" or "enable branch1")
        av_db: Voltage gain in dB
        rin_ohms: Input resistance in ohms
        bw_khz: 3dB bandwidth in kHz
        thd_percent: THD percentage
        swing_v: Output swing in V
        power_mw: Power consumption in mW
        decision: ACCEPT or REJECT
        reason: Reason for decision

    Returns:
        The CSV entry that was logged.
    """
    reason_clean = reason.replace(',', ';').replace('→', '->').replace('\n', ' ') if reason else ""
    change_clean = change_made.replace(',', ';').replace('\n', ' ') if change_made else ""

    entry = f"{iteration},{change_clean},{av_db:.2f},{rin_ohms:.0f},{bw_khz:.2f},{thd_percent:.4f},{swing_v:.3f},{power_mw:.3f},{decision},{reason_clean}"

    append_to_log(entry)
    return entry


def generate_summary() -> str:
    """
    Generate a summary of the optimization run using the LLM agent.

    Returns:
        Summary string
    """
    log_contents = read_log()

    if not log_contents:
        return "No optimization iterations logged."

    agent = create_reporting_agent()

    task = Task(
        description=f"""Generate a brief summary of this optimization run.
The primary goal was MINIMUM POWER CONSUMPTION.

LOG (CSV format):
{log_contents}

Include:
1. Total iterations
2. Number of ACCEPT vs REJECT decisions
3. Best power consumption achieved (lowest Power mW with ACCEPT decision)
4. Power reduction from first to best iteration
5. Final status (all specs met or stopped at max iterations)

Keep summary to 5-6 lines. Emphasize power savings.

/no_think""",
        expected_output="Brief summary emphasizing power optimization",
        agent=agent
    )

    crew = Crew(
        agents=[agent],
        tasks=[task],
        process=Process.sequential,
        verbose=True,
        max_rpm=10
    )

    return str(crew.kickoff()).strip()


def print_table():
    """Print the log as a formatted table."""
    log_contents = read_log()
    if not log_contents:
        print("No log entries.")
        return

    lines = log_contents.strip().split('\n')

    rows = []
    for line in lines:
        parts = line.split(',')
        rows.append(parts)

    if not rows:
        print("No data rows.")
        return

    num_cols = len(rows[0])
    col_widths = [0] * num_cols

    for row in rows:
        for i, cell in enumerate(row):
            if i < num_cols:
                col_widths[i] = max(col_widths[i], len(str(cell)))

    for i, row in enumerate(rows):
        formatted = " | ".join(
            str(row[j]).ljust(col_widths[j]) if j < len(row) else "".ljust(col_widths[j])
            for j in range(num_cols)
        )
        print(formatted)
        if i == 0:
            print("-" * len(formatted))


def get_best_iteration() -> dict:
    """
    Find the best iteration based on MINIMUM POWER with all specs met.
    
    Scoring priority:
    1. All specs met (ACCEPT decision with "All specs met" reason) - highest priority
    2. Among those, lowest power consumption wins
    3. If no "All specs met", find lowest power among accepted iterations

    Returns:
        Dict with best iteration info or None if no data.
    """
    log_contents = read_log()
    if not log_contents:
        return None

    lines = log_contents.strip().split('\n')
    if len(lines) < 2:
        return None

    all_specs_met = []
    accepted_iterations = []

    for line in lines[1:]:
        parts = line.split(',')
        if len(parts) < 10:
            continue

        try:
            iteration = int(parts[0])
            change = parts[1]
            av_db = float(parts[2])
            rin_ohms = float(parts[3])
            bw_khz = float(parts[4])
            thd = float(parts[5])
            swing_v = float(parts[6])
            power_mw = float(parts[7])
            decision = parts[8].strip().upper()
            reason = parts[9] if len(parts) > 9 else ""

            entry = {
                "iteration": iteration,
                "change": change,
                "av_db": av_db,
                "rin_ohms": rin_ohms,
                "bw_khz": bw_khz,
                "thd": thd,
                "swing_v": swing_v,
                "power_mw": power_mw,
                "decision": decision,
                "reason": reason
            }

            if decision == "ACCEPT":
                accepted_iterations.append(entry)
                if "all specs met" in reason.lower():
                    all_specs_met.append(entry)

        except (ValueError, IndexError):
            continue

    # Priority 1: Find lowest power among iterations where all specs were met
    if all_specs_met:
        best = min(all_specs_met, key=lambda x: x["power_mw"])
        return best

    # Priority 2: Find lowest power among all accepted iterations
    if accepted_iterations:
        best = min(accepted_iterations, key=lambda x: x["power_mw"])
        return best

    return None


def get_power_reduction() -> dict:
    """
    Calculate power reduction statistics.
    
    Returns:
        Dict with initial_power, best_power, reduction_mw, reduction_percent
    """
    log_contents = read_log()
    if not log_contents:
        return None

    lines = log_contents.strip().split('\n')
    if len(lines) < 2:
        return None

    initial_power = None
    best_power = float('inf')

    for line in lines[1:]:
        parts = line.split(',')
        if len(parts) < 9:
            continue

        try:
            power_mw = float(parts[7])
            decision = parts[8].strip().upper()

            if initial_power is None:
                initial_power = power_mw

            if decision == "ACCEPT" and power_mw < best_power:
                best_power = power_mw

        except (ValueError, IndexError):
            continue

    if initial_power is None or best_power == float('inf'):
        return None

    reduction_mw = initial_power - best_power
    reduction_percent = (reduction_mw / initial_power * 100) if initial_power > 0 else 0

    return {
        "initial_power": initial_power,
        "best_power": best_power,
        "reduction_mw": reduction_mw,
        "reduction_percent": reduction_percent
    }


if __name__ == "__main__":
    print("=" * 60)
    print("REPORTING AGENT TEST - POWER OPTIMIZATION")
    print("=" * 60)

    clear_log()
    print("Log cleared.")

    # Test iteration 1 - initial simulation (high power)
    print("\n" + "=" * 60)
    print("TEST 1: Log first iteration (initial, high power)")
    print("=" * 60)

    entry1 = log_iteration(
        iteration=1,
        change_made="initial",
        av_db=25.3,
        rin_ohms=10000000,
        bw_khz=50.0,
        thd_percent=0.45,
        swing_v=1.25,
        power_mw=15.0,
        decision="ACCEPT",
        reason="Initial simulation"
    )
    print(f"Entry: {entry1}")

    # Test iteration 2 - Rs1 change accepted (power reduced)
    print("\n" + "=" * 60)
    print("TEST 2: Log second iteration (Rs1 increased, power reduced)")
    print("=" * 60)

    entry2 = log_iteration(
        iteration=2,
        change_made="Rs1=150",
        av_db=24.8,
        rin_ohms=9500000,
        bw_khz=51.0,
        thd_percent=0.48,
        swing_v=1.20,
        power_mw=12.5,
        decision="ACCEPT",
        reason="All specs met"
    )
    print(f"Entry: {entry2}")

    # Test iteration 3 - branch disabled (more power reduction)
    print("\n" + "=" * 60)
    print("TEST 3: Log third iteration (branch disabled, more power reduction)")
    print("=" * 60)

    entry3 = log_iteration(
        iteration=3,
        change_made="disable branch1",
        av_db=24.5,
        rin_ohms=10200000,
        bw_khz=49.0,
        thd_percent=0.52,
        swing_v=1.15,
        power_mw=10.2,
        decision="ACCEPT",
        reason="All specs met"
    )
    print(f"Entry: {entry3}")

    # Test iteration 4 - rejected (specs regressed)
    print("\n" + "=" * 60)
    print("TEST 4: Log fourth iteration (rejected, too much power reduction)")
    print("=" * 60)

    entry4 = log_iteration(
        iteration=4,
        change_made="disable branch2",
        av_db=22.0,
        rin_ohms=10100000,
        bw_khz=42.0,
        thd_percent=0.65,
        swing_v=1.00,
        power_mw=8.5,
        decision="REJECT",
        reason="Specs regressed (4->3)"
    )
    print(f"Entry: {entry4}")

    # Test iteration 5 - accepted (Rtail increased)
    print("\n" + "=" * 60)
    print("TEST 5: Log fifth iteration (Rtail increased)")
    print("=" * 60)

    entry5 = log_iteration(
        iteration=5,
        change_made="Rtail=1.2k",
        av_db=24.2,
        rin_ohms=10050000,
        bw_khz=48.5,
        thd_percent=0.50,
        swing_v=1.18,
        power_mw=9.8,
        decision="ACCEPT",
        reason="All specs met"
    )
    print(f"Entry: {entry5}")

    # Show raw CSV
    print("\n" + "=" * 60)
    print("RAW CSV:")
    print("=" * 60)
    print(read_log())

    # Show full log as table
    print("\n" + "=" * 60)
    print("FULL LOG TABLE:")
    print("=" * 60)
    print_table()

    # Get best iteration (should be iteration 5 with lowest power while meeting specs)
    print("\n" + "=" * 60)
    print("BEST ITERATION (lowest power with all specs met):")
    print("=" * 60)
    best = get_best_iteration()
    if best:
        print(f"Iteration {best['iteration']}: {best['change']}")
        print(f"  Power: {best['power_mw']:.2f} mW (LOWEST)")
        print(f"  Gain: {best['av_db']:.2f} dB, BW: {best['bw_khz']:.2f} kHz, THD: {best['thd']:.4f}%")
    else:
        print("No accepted iterations found.")

    # Get power reduction stats
    print("\n" + "=" * 60)
    print("POWER REDUCTION STATS:")
    print("=" * 60)
    stats = get_power_reduction()
    if stats:
        print(f"Initial power: {stats['initial_power']:.2f} mW")
        print(f"Best power: {stats['best_power']:.2f} mW")
        print(f"Reduction: {stats['reduction_mw']:.2f} mW ({stats['reduction_percent']:.1f}%)")
    else:
        print("No power data available.")

    # Generate summary
    print("\n" + "=" * 60)
    print("SUMMARY:")
    print("=" * 60)
    summary = generate_summary()
    print(summary)