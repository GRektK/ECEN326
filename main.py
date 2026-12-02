"""
Main entry point for circuit optimization - Multi-Agent Loop
Optimization Goal: Minimize power consumption while meeting all specifications.
"""

import re
from tools import reset_simulations, initialize_netlists
from simulation_agent import run_simulation_task
from verification_agent import verify_results, parse_verification_result
from component_agent import check_component, parse_component_result
from operating_point_agent import check_operating_point, parse_operating_point_result
from decision_agent import make_decision, parse_decision_result
from planner_agent import plan_change, parse_planner_result
from reporting_agent import clear_log, log_iteration, print_table, generate_summary, get_best_iteration, get_power_reduction

from config import DESIGN_VARIABLES, MAX_RESISTOR_POWER, TRANSISTORS

# Design specifications (power is NOT a spec - we minimize it while meeting these)
SPECS = """
- Vcc: < 5 V
- Midband Gain: > 28 dB
- 3dB Bandwidth: > 200 kHz
- Rin: > 200000 ohms
- THD: < 3%
- V(vout) Peak-to-Peak: > 4 V
"""

TOTAL_SPECS = 5


def normalize_units_to_khz(text: str) -> str:
    """Convert all frequency values to kHz so agent only deals with one unit."""
    def replace_mhz(match):
        value = float(match.group(1))
        return f"{value * 1000} kHz"
    
    def replace_hz(match):
        value = float(match.group(1))
        return f"{value / 1000:.6g} kHz"
    
    text = re.sub(r'([\d.]+)\s*MHz', replace_mhz, text, flags=re.IGNORECASE)
    text = re.sub(r'([\d.]+)\s*(?<![kK])Hz\b', replace_hz, text, flags=re.IGNORECASE)
    
    return text


def normalize_units_to_mw(text: str) -> str:
    """Convert all power values to mW so agent only deals with one unit."""
    def replace_w(match):
        value = float(match.group(1))
        return f"{value * 1000} mW"
    
    def replace_uw(match):
        value = float(match.group(1))
        return f"{value / 1000:.6g} mW"
    
    text = re.sub(r'([\d.]+)\s*(?<![mu])W\b', replace_w, text, flags=re.IGNORECASE)
    text = re.sub(r'([\d.]+)\s*uW', replace_uw, text, flags=re.IGNORECASE)
    
    return text


def normalize_all_units(text: str) -> str:
    """Normalize all units to agent-friendly values."""
    text = normalize_units_to_khz(text)
    text = normalize_units_to_mw(text)
    return text


def extract_metrics(sim_results: str) -> dict:
    """Extract all metrics from simulation results for logging."""
    metrics = {
        "av_db": 0.0,
        "rin_ohms": 0.0,
        "bw_khz": 0.0,
        "thd_percent": 0.0,
        "swing_v": 0.0,
        "power_mw": 0.0
    }
    
    # Midband Gain from AC
    match = re.search(r'Midband Gain.*?:\s*([-\d.]+)\s*dB', sim_results)
    if match:
        metrics["av_db"] = float(match.group(1))
    
    # 3dB Bandwidth from AC
    match = re.search(r'3dB Bandwidth:\s*([\d.]+)\s*(kHz|MHz|Hz)', sim_results)
    if match:
        val = float(match.group(1))
        unit = match.group(2)
        if unit == "MHz":
            val *= 1000
        elif unit == "Hz":
            val /= 1000
        metrics["bw_khz"] = val
    
    # Input resistance from AC (Rin = -V(vin)/I(V1) at midband)
    # Try to find Rin if explicitly reported
    match = re.search(r'Rin:\s*([\d.]+)\s*(ohms|kohms|Mohms|k|M)?', sim_results, re.IGNORECASE)
    if match:
        val = float(match.group(1))
        unit = match.group(2) if match.group(2) else ""
        unit = unit.lower()
        if unit in ['kohms', 'k']:
            val *= 1000
        elif unit in ['mohms', 'm']:
            val *= 1e6
        metrics["rin_ohms"] = val
    else:
        # Calculate from OP results: Rin = V(vin) / |I(V2)|
        vin_match = re.search(r'V\(vin\):\s*([-\d.eE+]+)', sim_results)
        iv2_match = re.search(r'I\(V2\):\s*([-\d.eE+]+)', sim_results)
        if vin_match and iv2_match:
            vin = float(vin_match.group(1))
            iv2 = float(iv2_match.group(1))
            if abs(iv2) > 1e-15:
                metrics["rin_ohms"] = abs(vin / iv2)
    
    # THD from TRAN_LARGE
    match = re.search(r'=== TRAN_LARGE ===.*?THD:\s*([\d.]+)%', sim_results, re.DOTALL)
    if match:
        metrics["thd_percent"] = float(match.group(1))
    
    # Peak-to-Peak from TRAN_LARGE (swing)
    match = re.search(r'=== TRAN_LARGE ===.*?V\(vout\) Peak-to-Peak:\s*([\d.]+)\s*V', sim_results, re.DOTALL)
    if match:
        metrics["swing_v"] = float(match.group(1))
    
    # Power from TRAN_LARGE
    match = re.search(r'=== TRAN_LARGE ===.*?Avg Power.*?:\s*([\d.]+)\s*(mW|uW)', sim_results, re.DOTALL)
    if match:
        val = float(match.group(1))
        unit = match.group(2)
        if unit == "uW":
            val /= 1000
        metrics["power_mw"] = val
    
    return metrics


def extract_op_section(sim_results: str) -> str:
    """Extract the OP section from simulation results."""
    match = re.search(r'(=== OP ===.+?)(?===|$)', sim_results, re.DOTALL)
    if match:
        return match.group(1).strip()
    return ""


def extract_component_currents(op_section: str) -> dict:
    """Extract component currents from OP results."""
    currents = {}
    for match in re.finditer(r'I\(([RC]\d+)\):\s*([-\d.eE+]+)', op_section, re.IGNORECASE):
        component = match.group(1).upper()
        current = float(match.group(2))
        currents[component] = current
    return currents


def parse_component_value(value_str: str) -> float:
    """Convert component value string to numeric."""
    value_str = value_str.strip().lower()
    
    multipliers = {
        'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'm': 1e-3,
        'k': 1e3, 'meg': 1e6
    }
    
    match = re.match(r'^(\d+)([knupm])(\d+)$', value_str, re.IGNORECASE)
    if match:
        whole = match.group(1)
        unit = match.group(2).lower()
        frac = match.group(3)
        return float(f"{whole}.{frac}") * multipliers.get(unit, 1)
    
    match = re.match(r'^([\d.]+)\s*([a-zA-Z]*)$', value_str)
    if match:
        num = float(match.group(1))
        unit = match.group(2).lower()
        return num * multipliers.get(unit, 1)
    
    return None


def calculate_resistor_powers(currents: dict, component_values: dict) -> dict:
    """Calculate power dissipation for each resistor. P = I² × R"""
    powers = {}
    for comp, current in currents.items():
        if comp.startswith('R') and comp in component_values:
            r_str = component_values[comp]
            r_val = parse_component_value(r_str)
            if r_val:
                power = current ** 2 * r_val
                powers[comp] = power
    return powers


def build_op_check_string(op_section: str, component_values: dict, transistors: dict = None) -> str:
    """Build detailed operating point check string for the operating_point_agent."""
    currents = extract_component_currents(op_section)
    powers = calculate_resistor_powers(currents, component_values)
    
    lines = [op_section]
    
    if powers:
        lines.append("\nCALCULATED RESISTOR POWERS:")
        for comp, power in powers.items():
            status = "OK" if power < MAX_RESISTOR_POWER else "EXCEEDS LIMIT"
            lines.append(f"  P({comp}) = {power*1000:.4f} mW ({status})")
    
    return "\n".join(lines)


def extract_change_from_planner(planner_result: str) -> str:
    """Extract the actual change command from planner output."""
    result = planner_result.strip()
    
    match = re.search(r'([A-Za-z]+\d*)\s*=\s*([\d.]+[kKmMuUnNpP]?)', result, re.IGNORECASE)
    if match:
        return f"{match.group(1)}={match.group(2)}"
    
    match = re.search(r'(enable|disable)\s+(branch\d+)', result, re.IGNORECASE)
    if match:
        return f"{match.group(1).lower()} {match.group(2).lower()}"
    
    if "none" in result.lower():
        return "none"
    
    return result


def update_state_from_change(state: dict, change: str) -> dict:
    """Update component state dict based on a change string."""
    new_state = state.copy()
    
    match = re.match(r'([A-Za-z]+\d*)\s*=\s*(.+)', change, re.IGNORECASE)
    if match:
        component = match.group(1)
        value = match.group(2).strip()
        new_state[component] = value
    
    return new_state


def run_optimization_loop(max_iterations: int = 10, transistors: dict = None):
    """
    Run the optimization loop until max iterations reached.
    Goal: Minimize power consumption while meeting all specifications.
    """
    print("=" * 60)
    print("CIRCUIT OPTIMIZATION - MINIMUM POWER")
    print("=" * 60)
    print(f"\nSpecifications:\n{SPECS}")
    print("Goal: MINIMIZE POWER while meeting all specs")
    print("=" * 60)
    
    reset_simulations()
    initialize_netlists()
    clear_log()
    print("Initialized netlists and cleared log.\n")
    
    previous_pass_count = 0
    previous_results = None
    previous_power = float('inf')
    current_state = dict(DESIGN_VARIABLES)
    suggestion = "Run initial simulation"
    
    if transistors is None:
        transistors = TRANSISTORS
    
    for iteration in range(1, max_iterations + 1):
        print(f"\n{'=' * 60}")
        print(f"ITERATION {iteration}")
        print("=" * 60)
        
        # === STEP 1: PLANNER AGENT ===
        if iteration == 1:
            change = "none"
            request = "Run simulation"
        else:
            print("\n--- Planner Agent ---")
            planner_output = plan_change(
                suggestion=suggestion,
                current_state=current_state
            )
            change = extract_change_from_planner(planner_output)
            print(f"Planner proposed: {change}")
            
            if change == "none" or not change:
                request = "Run simulation"
                change = "none"
            else:
                request = f"{change}, then run simulation"
        
        # === STEP 2: SIMULATION AGENT ===
        print("\n--- Simulation Agent ---")
        print(f"Request: {request}")
        sim_results = run_simulation_task(request)
        print("Simulation completed.")
        
        metrics = extract_metrics(sim_results)
        op_section = extract_op_section(sim_results)
        
        print(f"  Gain: {metrics['av_db']:.2f} dB")
        print(f"  BW: {metrics['bw_khz']:.2f} kHz")
        print(f"  THD: {metrics['thd_percent']:.4f}%")
        print(f"  Power: {metrics['power_mw']:.3f} mW")
        
        # === STEP 3: VERIFICATION AGENT ===
        print("\n--- Verification Agent ---")
        normalized_specs = normalize_all_units(SPECS)
        normalized_results = normalize_all_units(sim_results)
        
        verify_result = verify_results(
            specs=normalized_specs,
            current_results=normalized_results
        )
        parsed_verify = parse_verification_result(verify_result)
        print(f"Pass: {parsed_verify['pass_count']} of {parsed_verify['total_specs']}")
        print(f"First fail: {parsed_verify['first_fail']}")
        
        # === STEP 4: COMPONENT AGENT ===
        print("\n--- Component Agent ---")
        if change and change != "none":
            comp_result = check_component(change)
            parsed_comp = parse_component_result(comp_result)
            comp_check = "REALISTIC" if parsed_comp["realistic"] else comp_result
        else:
            comp_check = "REALISTIC"
            parsed_comp = {"realistic": True}
        print(f"Component check: {comp_check}")
        
        # === STEP 5: OPERATING POINT AGENT ===
        print("\n--- Operating Point Agent ---")
        op_check_input = build_op_check_string(op_section, current_state, transistors)
        
        component_values_numeric = {}
        for comp, val in current_state.items():
            if comp.startswith('R'):
                numeric = parse_component_value(val)
                if numeric:
                    component_values_numeric[comp] = numeric
        
        op_result = check_operating_point(
            op_results=op_check_input,
            component_values=component_values_numeric,
            transistors=transistors
        )
        parsed_op = parse_operating_point_result(op_result)
        op_check = "REALISTIC" if parsed_op["realistic"] else op_result
        print(f"Operating point check: {op_check}")
        
        # === STEP 6: DECISION AGENT ===
        print("\n--- Decision Agent ---")
        decision_result = make_decision(
            pass_count=parsed_verify["pass_count"],
            fail_count=parsed_verify["fail_count"],
            total_specs=parsed_verify["total_specs"] or TOTAL_SPECS,
            previous_pass_count=previous_pass_count,
            first_fail=parsed_verify["first_fail"] or "None",
            component_check=comp_check,
            operating_point_check=op_check
        )
        parsed_decision = parse_decision_result(decision_result)
        print(f"Decision: {parsed_decision['decision']}")
        print(f"Reason: {parsed_decision['reason']}")
        print(f"Suggestion: {parsed_decision['suggestion']}")
        
        # === STEP 7: REPORTING AGENT ===
        print("\n--- Reporting Agent ---")
        log_iteration(
            iteration=iteration,
            change_made=change if change else "initial",
            av_db=metrics["av_db"],
            rin_ohms=metrics["rin_ohms"],
            bw_khz=metrics["bw_khz"],
            thd_percent=metrics["thd_percent"],
            swing_v=metrics["swing_v"],
            power_mw=metrics["power_mw"],
            decision=parsed_decision["decision"] or "ACCEPT",
            reason=parsed_decision["reason"] or ""
        )
        print("Iteration logged.")
        
        # === STEP 8: UPDATE STATE ===
        if parsed_decision["decision"] == "ACCEPT":
            previous_pass_count = parsed_verify["pass_count"]
            previous_results = sim_results
            previous_power = metrics["power_mw"]
            if change and change != "none":
                current_state = update_state_from_change(current_state, change)
            print(f"\nChange ACCEPTED. Power: {metrics['power_mw']:.3f} mW")
            print(f"State: {current_state}")
        else:
            print("\nChange REJECTED. Reverting.")
        
        # === STEP 9: UPDATE SUGGESTION ===
        # Always get suggestion from decision agent - it will suggest power reduction if all specs pass
        suggestion = parsed_decision["suggestion"] or parsed_verify["first_fail"] or "Reduce power. Increase resistors or disable a branch"
    
    # === FINAL OUTPUT ===
    print("\n" + "=" * 60)
    print("OPTIMIZATION COMPLETE")
    print("=" * 60)
    
    print("\n" + "=" * 60)
    print("OPTIMIZATION LOG:")
    print("=" * 60)
    print_table()
    
    # Power reduction stats
    print("\n" + "=" * 60)
    print("POWER OPTIMIZATION RESULTS:")
    print("=" * 60)
    stats = get_power_reduction()
    if stats:
        print(f"Initial power: {stats['initial_power']:.3f} mW")
        print(f"Best power: {stats['best_power']:.3f} mW")
        print(f"Reduction: {stats['reduction_mw']:.3f} mW ({stats['reduction_percent']:.1f}%)")
    
    best = get_best_iteration()
    if best:
        print(f"\nBest iteration: {best['iteration']} ({best['change']})")
        print(f"  Power: {best['power_mw']:.3f} mW")
        print(f"  Gain: {best['av_db']:.2f} dB, BW: {best['bw_khz']:.2f} kHz, THD: {best['thd']:.4f}%")
    
    print("\n" + "=" * 60)
    print("SUMMARY:")
    print("=" * 60)
    summary = generate_summary()
    print(summary)
    
    return previous_results


if __name__ == "__main__":
    result = run_optimization_loop(max_iterations=50, transistors=TRANSISTORS)