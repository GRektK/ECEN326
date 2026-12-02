"""
LTspice tools for CrewAI agents.
"""

import math
import re
import subprocess
import time
from pathlib import Path
from crewai.tools import tool

from config import LTSPICE_PATH, TEMPLATE_DIR, SIMULATION_DIR, SIM_TYPES, BRANCHES, DESIGN_VARIABLES


def initialize_netlists():
    """Copy all templates to working directory and substitute design variables."""
    for sim_type in SIM_TYPES:
        template_path = TEMPLATE_DIR / f"template_{sim_type}.cir"
        working_path = SIMULATION_DIR / f"simulation_{sim_type}.cir"
        
        if template_path.exists():
            if not working_path.exists() or working_path.stat().st_size == 0:
                content = template_path.read_text()
                # Substitute design variables
                for var, value in DESIGN_VARIABLES.items():
                    content = content.replace(f"{{{var}}}", value)
                working_path.write_text(content)


def reset_simulations():
    """Delete all working netlists to force fresh copy from templates."""
    for f in SIMULATION_DIR.glob("simulation_*"):
        f.unlink()


def get_working_netlist(sim_type: str) -> str:
    """Get current working netlist or create from template if none exists."""
    working_path = SIMULATION_DIR / f"simulation_{sim_type}.cir"
    template_path = TEMPLATE_DIR / f"template_{sim_type}.cir"
    
    if not working_path.exists() or working_path.stat().st_size == 0:
        if template_path.exists():
            content = template_path.read_text()
            for var, value in DESIGN_VARIABLES.items():
                content = content.replace(f"{{{var}}}", value)
            working_path.write_text(content)
            return content
        else:
            raise FileNotFoundError(f"No netlist found for {sim_type}")
    
    return working_path.read_text()


def save_netlist(sim_type: str, content: str) -> Path:
    """Save netlist to working directory. Refuses to write empty content."""
    if not content or not content.strip():
        raise ValueError(f"Refusing to write empty netlist for {sim_type}")
    
    output_path = SIMULATION_DIR / f"simulation_{sim_type}.cir"
    output_path.write_text(content)
    return output_path


def modify_single_netlist(netlist: str, component: str, new_value: str) -> tuple[str, str | None]:
    """
    Modify a component in a single netlist.
    Handles both direct component names (R1, R2) and shared variables (Rs1, Rs2, Rs3, Rin).
    """
    component = component.strip()
    new_value = new_value.strip()
    
    # Check if this is a shared design variable (Rs1, Rs2, Rs3, Rin, Rfb, Rf, Rload, Rtail, Rc, Cc)
    if component in DESIGN_VARIABLES:
        # Replace all instances of {component} with new_value
        old_pattern = re.compile(r'\{' + re.escape(component) + r'\}', re.IGNORECASE)
        if old_pattern.search(netlist):
            new_netlist = old_pattern.sub(new_value, netlist)
            return new_netlist, f"{component}: {{}} -> {new_value}"
        return netlist, None
    
    # Direct component modification (R1, R2, C1, etc.) - original logic
    component_upper = component.upper()
    
    if component_upper.startswith(('R', 'C', 'L')):
        pattern = rf'^(\*?)({component_upper}\s+\S+\s+\S+\s+)(\S+)(.*)$'
    elif component_upper.startswith(('V', 'I')):
        pattern = rf'^(\*?)({component_upper}\s+\S+\s+\S+\s+(?:DC\s+|AC\s+|SIN\s*\([^)]*\)\s*)?)(\S+)(.*)$'
    else:
        pattern = rf'^(\*?)({component_upper}\s+.*?\s+)(\S+)(\s*)$'
    
    new_lines = []
    change = None
    for line in netlist.split('\n'):
        line_match = re.match(pattern, line, re.IGNORECASE)
        if line_match:
            comment = line_match.group(1)
            prefix = line_match.group(2)
            old_value = line_match.group(3)
            suffix = line_match.group(4)
            new_lines.append(f"{comment}{prefix}{new_value}{suffix}")
            status = "(commented)" if comment else "(active)"
            change = f"{component_upper}: {old_value} -> {new_value} {status}"
        else:
            new_lines.append(line)
    
    return '\n'.join(new_lines), change


@tool("Modify Netlist")
def modify_netlist(modifications: str) -> str:
    """
    Modify component values in ALL netlists (op, ac, tran_large, tran_small).
    Supports shared variables: Rs1, Rs2, Rs3, Rin, Rfb, Rf, Rload, Rtail, Rc, Cc
    
    Args:
        modifications: Modifications in format "COMPONENT=VALUE" or "C1=V1, C2=V2"
                      Examples: "Rs1=100", "Rc=22", "Cc=100p", "R1=3.3k"
    
    Returns:
        Status message with changes made.
    """
    try:
        initialize_netlists()
        all_changes = []
        failed = []
        
        for mod in modifications.split(','):
            if '=' not in mod:
                continue
            component, new_value = mod.split('=', 1)
            component = component.strip()
            new_value = new_value.strip()
            
            found = False
            for sim_type in SIM_TYPES:
                try:
                    netlist = get_working_netlist(sim_type)
                    new_netlist, change = modify_single_netlist(netlist, component, new_value)
                    if change:
                        save_netlist(sim_type, new_netlist)
                        found = True
                except FileNotFoundError:
                    continue
                except ValueError as e:
                    return f"ERROR: {e}"
            
            if found:
                all_changes.append(f"{component}={new_value}")
            else:
                failed.append(component)
        
        if failed and not all_changes:
            return f"ERROR: Component(s) not found: {', '.join(failed)}"
        elif failed:
            return f"PARTIAL SUCCESS: Modified {', '.join(all_changes)}. NOT FOUND: {', '.join(failed)}"
        elif all_changes:
            return f"SUCCESS: Modified in all netlists: {', '.join(all_changes)}"
        else:
            return f"ERROR: No valid modifications in: {modifications}"
    
    except Exception as e:
        return f"ERROR: {e}"


@tool("Toggle Branch")
def toggle_branch(branch: str, enable: bool) -> str:
    """
    Enable or disable a parallel branch in ALL netlists.
    
    Args:
        branch: Branch name (branch1-branch7)
        enable: True to enable (uncomment), False to disable (comment out)
    
    Returns:
        Status message.
    """
    try:
        initialize_netlists()
        branch = branch.strip().lower()
        
        if branch not in BRANCHES:
            available = ", ".join(f"{k}" for k in BRANCHES.keys())
            return f"ERROR: Unknown branch '{branch}'. Available: {available}"
        
        total_changes = 0
        branch_upper = branch.upper()
        start_marker = f"*{branch_upper}_START"
        end_marker = f"*{branch_upper}_END"
        
        for sim_type in SIM_TYPES:
            try:
                netlist = get_working_netlist(sim_type)
                original_netlist = netlist
                
                lines = netlist.split('\n')
                new_lines = []
                in_branch = False
                
                for line in lines:
                    if start_marker in line.upper():
                        in_branch = True
                        new_lines.append(line)
                        continue
                    elif end_marker in line.upper():
                        in_branch = False
                        new_lines.append(line)
                        continue
                    
                    if in_branch:
                        line_stripped = line.lstrip('*').strip()
                        if line_stripped and not line_stripped.startswith('*'):
                            if enable:
                                if line.startswith('*'):
                                    new_lines.append(line[1:])
                                    total_changes += 1
                                else:
                                    new_lines.append(line)
                            else:
                                if not line.startswith('*'):
                                    new_lines.append('*' + line)
                                    total_changes += 1
                                else:
                                    new_lines.append(line)
                        else:
                            new_lines.append(line)
                    else:
                        new_lines.append(line)
                
                new_netlist = '\n'.join(new_lines)
                if new_netlist != original_netlist:
                    save_netlist(sim_type, new_netlist)
            
            except FileNotFoundError:
                continue
            except ValueError as e:
                return f"ERROR: {e}"
        
        action = "enabled" if enable else "disabled"
        
        if total_changes == 0:
            return f"WARNING: {branch} already {action} or markers not found"
        
        return f"SUCCESS: {branch} {action} in all netlists"
    
    except Exception as e:
        return f"ERROR: {e}"


def parse_op_results(raw_path: Path) -> str:
    """Parse operating point results."""
    content = raw_path.read_text(errors='ignore')
    
    lines = content.strip().split('\n')
    variables = []
    values = []
    section = 'header'
    
    for line in lines:
        line_stripped = line.rstrip()
        
        if line_stripped.startswith('Variables:'):
            section = 'variables'
            continue
        elif line_stripped.startswith('Values:'):
            section = 'values'
            continue
        
        if section == 'variables':
            parts = line_stripped.split()
            if len(parts) >= 3 and parts[0].isdigit():
                variables.append(parts[1])
        
        elif section == 'values':
            parts = line_stripped.split()
            if len(parts) == 2 and parts[0].isdigit():
                values = [float(parts[1])]
            elif len(parts) == 1:
                try:
                    values.append(float(parts[0]))
                except ValueError:
                    pass
    
    result_lines = []
    for i, var in enumerate(variables):
        if i < len(values):
            result_lines.append(f"  {var}: {values[i]:.6g}")
    
    return '\n'.join(result_lines)


def parse_ac_results(raw_path: Path) -> str:
    """Parse AC sweep results."""
    content = raw_path.read_text(errors='ignore')
    
    lines = content.strip().split('\n')
    variables = []
    section = 'header'
    data_points = []
    current_point = []
    
    for line in lines:
        line_stripped = line.rstrip()
        
        if line_stripped.startswith('Variables:'):
            section = 'variables'
            continue
        elif line_stripped.startswith('Values:'):
            section = 'values'
            continue
        
        if section == 'variables':
            parts = line_stripped.split()
            if len(parts) >= 3 and parts[0].isdigit():
                variables.append(parts[1])
        
        elif section == 'values':
            parts = line_stripped.split()
            if len(parts) == 2 and parts[0].isdigit():
                if current_point:
                    data_points.append(current_point)
                current_point = [parts[1]]
            elif len(parts) == 1:
                current_point.append(parts[0])
    
    if current_point:
        data_points.append(current_point)
    
    if not data_points:
        return "  No AC data found"
    
    # Find V(Vo) index
    vout_idx = None
    for i, var in enumerate(variables):
        var_lower = var.lower()
        if var_lower in ['v(vo)', 'v(vout)']:
            vout_idx = i
            break
    
    if vout_idx is None:
        return "  ERROR: V(Vo) not found in AC results"
    
    freq_data = []
    for point in data_points:
        try:
            freq_str = point[0]
            freq = float(freq_str.split(',')[0]) if ',' in freq_str else float(freq_str)
            
            if vout_idx < len(point):
                vout_str = point[vout_idx]
                if ',' in vout_str:
                    real, imag = map(float, vout_str.split(','))
                else:
                    real, imag = float(vout_str), 0.0
                
                magnitude = math.sqrt(real**2 + imag**2)
                gain_db = 20 * math.log10(magnitude) if magnitude > 0 else -999
                phase_deg = math.degrees(math.atan2(imag, real))
                freq_data.append((freq, gain_db, phase_deg))
        except (ValueError, IndexError):
            continue
    
    if not freq_data:
        return "  ERROR: Could not parse AC frequency data"
    
    # Midband gain at 10 kHz
    midband_gain, midband_phase = None, None
    for freq, gain, phase in freq_data:
        if abs(freq - 10000) < freq * 0.1:
            midband_gain, midband_phase = gain, phase
            break
    
    if midband_gain is None:
        closest = min(freq_data, key=lambda x: abs(x[0] - 10000))
        midband_gain, midband_phase = closest[1], closest[2]
    
    # 3dB point
    target_gain = midband_gain - 3
    f3db = None
    for i in range(len(freq_data) - 1):
        freq1, gain1, _ = freq_data[i]
        freq2, gain2, _ = freq_data[i + 1]
        if gain1 >= target_gain and gain2 < target_gain:
            if gain1 != gain2:
                f3db = freq1 + (freq2 - freq1) * (gain1 - target_gain) / (gain1 - gain2)
            else:
                f3db = freq1
            break
    
    # Phase margin
    phase_margin = None
    for i in range(len(freq_data) - 1):
        freq1, gain1, phase1 = freq_data[i]
        freq2, gain2, phase2 = freq_data[i + 1]
        if gain1 >= 0 and gain2 < 0:
            if gain1 != gain2:
                ratio = gain1 / (gain1 - gain2)
                phase_at_crossover = phase1 + ratio * (phase2 - phase1)
                phase_margin = 180 + phase_at_crossover
            break
    
    result_lines = [f"  Midband Gain (10kHz): {midband_gain:.2f} dB"]
    result_lines.append(f"  Midband Phase: {midband_phase:.2f} deg")
    
    if f3db is not None:
        if f3db >= 1e6:
            result_lines.append(f"  3dB Bandwidth: {f3db/1e6:.3f} MHz")
        elif f3db >= 1e3:
            result_lines.append(f"  3dB Bandwidth: {f3db/1e3:.3f} kHz")
        else:
            result_lines.append(f"  3dB Bandwidth: {f3db:.3f} Hz")
    else:
        result_lines.append("  3dB Bandwidth: Not found")
    
    if phase_margin is not None:
        result_lines.append(f"  Phase Margin: {phase_margin:.2f} deg")
    else:
        result_lines.append("  Phase Margin: N/A")
    
    return '\n'.join(result_lines)


def parse_tran_results(raw_path: Path, log_path: Path, sim_label: str) -> str:
    """Parse transient results."""
    content = raw_path.read_text(errors='ignore')
    
    lines = content.strip().split('\n')
    variables = []
    section = 'header'
    data_points = []
    current_point = []
    
    for line in lines:
        line_stripped = line.rstrip()
        
        if line_stripped.startswith('Variables:'):
            section = 'variables'
            continue
        elif line_stripped.startswith('Values:'):
            section = 'values'
            continue
        
        if section == 'variables':
            parts = line_stripped.split()
            if len(parts) >= 3 and parts[0].isdigit():
                variables.append(parts[1])
        
        elif section == 'values':
            parts = line_stripped.split()
            if len(parts) == 2 and parts[0].isdigit():
                if current_point:
                    data_points.append(current_point)
                current_point = [float(parts[1])]
            elif len(parts) == 1:
                try:
                    current_point.append(float(parts[0]))
                except ValueError:
                    pass
    
    if current_point:
        data_points.append(current_point)
    
    # Find indices
    vout_idx, vin_idx, iv1_idx = None, None, None
    for i, var in enumerate(variables):
        var_lower = var.lower()
        if var_lower in ['v(vo)', 'v(vout)']:
            vout_idx = i
        elif var_lower == 'v(vin)':
            vin_idx = i
        elif var_lower == 'i(v1)':
            iv1_idx = i
    
    result_lines = []
    
    # Peak-to-peak
    if vout_idx is not None and data_points:
        vout_values = [p[vout_idx] for p in data_points if vout_idx < len(p)]
        if vout_values:
            vout_pp = max(vout_values) - min(vout_values)
            result_lines.append(f"  V(vout) Peak-to-Peak: {vout_pp:.6g} V")
    
    # Average power
    if vin_idx is not None and iv1_idx is not None and data_points:
        power_values = []
        for p in data_points:
            if vin_idx < len(p) and iv1_idx < len(p):
                power_values.append(-p[vin_idx] * p[iv1_idx])
        
        if power_values:
            avg_power = sum(power_values) / len(power_values)
            if abs(avg_power) >= 1e-3:
                result_lines.append(f"  Avg Power (source): {avg_power*1000:.4f} mW")
            else:
                result_lines.append(f"  Avg Power (source): {avg_power*1e6:.4f} uW")

    # Get THD from log file
    thd = None
    if log_path.exists():
        log_content = log_path.read_text(errors='ignore')

        for line in log_content.split('\n'):
            if 'Total Harmonic Distortion' in line:
                thd_match = re.search(r'([\d.]+)%', line)
                if thd_match:
                    thd = float(thd_match.group(1))
                    break

    if thd is not None:
        result_lines.append(f"  THD: {thd:.6f}%")
    else:
        result_lines.append(f"  THD: Not found in log")

    return '\n'.join(result_lines)


@tool("Run Simulation")
def run_simulation() -> str:
    """
    Run all simulations (op, ac, tran_large, tran_small) and return combined results.

    Returns:
        Combined results from all simulation types.
    """
    initialize_netlists()
    results = []

    for sim_type in SIM_TYPES:
        netlist_path = SIMULATION_DIR / f"simulation_{sim_type}.cir"

        if not netlist_path.exists() or netlist_path.stat().st_size == 0:
            template_path = TEMPLATE_DIR / f"template_{sim_type}.cir"
            if template_path.exists():
                content = template_path.read_text()
                for var, value in DESIGN_VARIABLES.items():
                    content = content.replace(f"{{{var}}}", value)
                netlist_path.write_text(content)
            else:
                results.append(f"=== {sim_type.upper()} ===\nERROR: No template found")
                continue

        if netlist_path.stat().st_size == 0:
            results.append(f"=== {sim_type.upper()} ===\nERROR: Netlist is empty")
            continue

        for suffix in ['.raw', '.log', '.op.raw']:
            old_file = netlist_path.with_suffix(suffix)
            if old_file.exists():
                old_file.unlink()

        try:
            subprocess.run(
                [LTSPICE_PATH, "-b", "-ascii", str(netlist_path)],
                capture_output=True,
                timeout=120
            )

            time.sleep(0.3)

            raw_path = netlist_path.with_suffix('.raw')
            log_path = netlist_path.with_suffix('.log')

            if not raw_path.exists():
                log_content = log_path.read_text(errors='ignore') if log_path.exists() else "No log"
                results.append(f"=== {sim_type.upper()} ===\nERROR: Simulation failed\n{log_content}")
                continue

            if sim_type == "op":
                parsed = parse_op_results(raw_path)
            elif sim_type == "ac":
                parsed = parse_ac_results(raw_path)
            else:
                label = "Large Signal" if sim_type == "tran_large" else "Small Signal"
                parsed = parse_tran_results(raw_path, log_path, label)

            results.append(f"=== {sim_type.upper()} ===\n{parsed}")

        except subprocess.TimeoutExpired:
            results.append(f"=== {sim_type.upper()} ===\nERROR: Timeout")
        except Exception as e:
            results.append(f"=== {sim_type.upper()} ===\nERROR: {e}")

    return "SUCCESS: All simulations completed.\n\n" + "\n\n".join(results)


if __name__ == "__main__":
    print("=" * 60)
    print("TOOLS TEST")
    print("=" * 60)

    # Test initialization
    print("\n--- Testing initialize_netlists ---")
    reset_simulations()
    initialize_netlists()
    print("Netlists initialized.")

    # Test modify_netlist
    print("\n--- Testing modify_netlist ---")
    result = modify_netlist("Rs1=100")
    print(f"Result: {result}")

    # Test toggle_branch
    print("\n--- Testing toggle_branch ---")
    result = toggle_branch("branch1", True)
    print(f"Result: {result}")

    # Test run_simulation
    print("\n--- Testing run_simulation ---")
    result = run_simulation()
    print(f"Result:\n{result}")