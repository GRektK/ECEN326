"""
Planner Agent - Proposes specific design changes based on decision agent's suggestion.
"""

import re
from crewai import Agent, Task, Crew, Process, LLM

from config import (
    LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE,
    AVAILABLE_RESISTORS, AVAILABLE_CAPACITORS,
    DESIGN_VARIABLES, BRANCHES, COMPONENT_EFFECTS
)


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def create_planner_agent():
    llm = create_llm()

    return Agent(
        role="Circuit Design Planner",
        goal="Propose ONE specific design change to improve the circuit",
        backstory="""You propose specific design changes for circuit optimization.

Output format examples:
- "Rs1=100"
- "Rs2=1.5"
- "Rs3=2.2"
- "Rin=10M"
- "Rfb=22k"
- "Rf=100k"
- "Rload=470"
- "Rtail=1k"
- "Rc=10"
- "Cc=47p"
- "enable branch1"
- "disable branch3"
- "none"

Rules:
- Output ONLY the change, nothing else
- Only use values from the available list provided
- Pick ONE component from the RELEVANT COMPONENTS list
- Do NOT suggest changing transistor voltages directly (Vgs, Vdg, Vsg)
- Instead, change resistors that affect transistor bias

/no_think""",
        llm=llm,
        verbose=True,
        max_iter=3
    )


def identify_relevant_components(suggestion: str) -> list:
    """
    Identify which components are relevant based on the suggestion.
    """
    suggestion_lower = suggestion.lower()

    # Check for specific design variable mentioned (e.g., "Change Rs1")
    for var in DESIGN_VARIABLES.keys():
        if var.lower() in suggestion_lower:
            return [var]

    # Check for transistor operating point issues - map to bias resistors
    if 'vgs' in suggestion_lower or 'vsg' in suggestion_lower or 'vdg' in suggestion_lower or 'vgd' in suggestion_lower:
        return COMPONENT_EFFECTS.get("Vgs", list(DESIGN_VARIABLES.keys())[:3])

    # Check for power issues
    if 'power' in suggestion_lower or 'p(' in suggestion_lower:
        return COMPONENT_EFFECTS.get("power", list(DESIGN_VARIABLES.keys()))

    # Check for bandwidth
    if 'bandwidth' in suggestion_lower or 'bw' in suggestion_lower or '3db' in suggestion_lower:
        return COMPONENT_EFFECTS.get("bandwidth", ["Rc", "Cc", "Rload", "Rfb"])

    # Check for gain
    if 'gain' in suggestion_lower:
        return COMPONENT_EFFECTS.get("gain", ["Rs1", "Rs2", "Rload", "Rf", "Rfb"])

    # Check for THD or swing
    if 'thd' in suggestion_lower or 'distortion' in suggestion_lower or 'swing' in suggestion_lower:
        return COMPONENT_EFFECTS.get("THD", ["Rs3", "branch1", "branch2", "branch3"])

    # Check for phase margin
    if 'phase' in suggestion_lower or 'margin' in suggestion_lower:
        return COMPONENT_EFFECTS.get("phase_margin", ["Rc", "Cc"])

    # Default: return first few design variables
    relevant = list(DESIGN_VARIABLES.keys())[:4]

    return relevant


def get_direction_hint(suggestion: str) -> str:
    """
    Determine if we should increase or decrease based on the suggestion.
    """
    suggestion_lower = suggestion.lower()

    # Check for explicit direction
    if '>' in suggestion and 'fail' in suggestion_lower:
        # Spec like "> 45 kHz" failed means value is too low, need to increase
        return "Try INCREASING the parameter (use a LARGER value)."
    elif '<' in suggestion and 'fail' in suggestion_lower:
        # Spec like "< 55 kHz" failed means value is too high, need to decrease
        return "Try DECREASING the parameter (use a SMALLER value)."

    return ""


def get_available_list(component: str) -> list:
    """Get the appropriate available values list based on component type."""
    component = component.upper()

    # Design variables that are resistors
    resistor_vars = ["RS1", "RS2", "RS3", "RIN", "RFB", "RF", "RLOAD", "RTAIL", "RC"]
    capacitor_vars = ["CC"]

    if component in resistor_vars or component.startswith('R'):
        return AVAILABLE_RESISTORS
    elif component in capacitor_vars or component.startswith('C'):
        return AVAILABLE_CAPACITORS
    else:
        return []


def plan_change(suggestion: str, current_state: dict = None) -> str:
    """
    Plan a specific design change based on the decision agent's suggestion.

    Args:
        suggestion: Suggestion from decision agent
        current_state: Optional dict of current component values

    Returns:
        Specific change like "Rs1=100" or "enable branch1" or "none"
    """
    # Handle "No changes needed"
    if not suggestion or "no changes needed" in suggestion.lower():
        return "none"

    # Use current_state if provided, otherwise use defaults
    state = current_state if current_state else dict(DESIGN_VARIABLES)

    agent = create_planner_agent()

    # Identify relevant components
    relevant_components = identify_relevant_components(suggestion)

    # Determine direction hint
    direction_hint = get_direction_hint(suggestion)

    # Get current values for relevant components
    relevant_state = {k: state.get(k, DESIGN_VARIABLES.get(k, "?")) for k in relevant_components}
    relevant_state_str = "\n".join([f"  {k} = {v} (current)" for k, v in relevant_state.items()])

    # Get available values for relevant components (truncate to avoid token limit)
    available_str = ""
    for comp in relevant_components:
        if comp.startswith("branch"):
            continue
        vals = get_available_list(comp)
        if vals:
            # Show a subset around common values
            available_str += f"\n{comp} available values: {', '.join(vals[:30])}..."

    # List available branches
    branch_list = ", ".join(BRANCHES.keys())

    task = Task(
        description=f"""Propose ONE specific design change.

SUGGESTION FROM DECISION AGENT:
{suggestion}

RELEVANT COMPONENTS TO CHANGE (pick ONE):
{relevant_state_str}

{direction_hint}

AVAILABLE RESISTOR/CAPACITOR VALUES:{available_str}

AVAILABLE BRANCHES TO TOGGLE:
{branch_list}

Pick ONE component from the relevant list and ONE value from its available values.
Output ONLY the change (e.g., "Rs1=100" or "Rc=22" or "Cc=100p" or "enable branch1"):

/no_think""",
        expected_output="Single change like Rs1=100 or enable branch1",
        agent=agent
    )

    crew = Crew(
        agents=[agent],
        tasks=[task],
        process=Process.sequential,
        verbose=True,
        max_rpm=10
    )

    result = str(crew.kickoff()).strip()

    # Clean up result - extract just the change
    lines = result.split('\n')
    for line in lines:
        line = line.strip()
        # Check for component=value pattern
        if re.match(r'^[A-Za-z]+\d*\s*=\s*[\d.]+[kKmMuUnNpP]?$', line):
            return line
        # Check for branch toggle
        if line.lower().startswith("enable ") or line.lower().startswith("disable "):
            return line
        if line.lower() == "none":
            return "none"

    return result


def parse_planner_result(result: str) -> dict:
    """
    Parse the planner result into structured data.
    """
    parsed = {
        "change": None,
        "component": None,
        "value": None,
        "is_branch_toggle": False
    }

    result = result.strip()

    # Check for branch toggle
    match = re.match(r'^(enable|disable)\s+(\S+)$', result, re.IGNORECASE)
    if match:
        parsed["change"] = result
        parsed["is_branch_toggle"] = True
        parsed["component"] = match.group(2)
        parsed["value"] = match.group(1).lower()
        return parsed

    # Check for component=value
    match = re.match(r'^(\w+)\s*=\s*(.+)$', result, re.IGNORECASE)
    if match:
        parsed["change"] = result
        parsed["component"] = match.group(1)
        parsed["value"] = match.group(2).strip()
        return parsed

    # Check for "none"
    if result.lower() == "none":
        parsed["change"] = "none"
        return parsed

    return parsed


if __name__ == "__main__":
    print("=" * 60)
    print("PLANNER AGENT TEST")
    print("=" * 60)

    # Test case 1: Bandwidth too high
    print("\n" + "=" * 60)
    print("TEST 1: Bandwidth too high (56 kHz > 55 kHz)")
    print("Expected: Change Rc, Cc, Rload, or Rfb")
    print("=" * 60)

    result = plan_change(
        suggestion="Change 3dB Bandwidth. 3dB Bandwidth: < 55 kHz -> 56.00 kHz -> FAIL"
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 2: Bandwidth too low
    print("\n" + "=" * 60)
    print("TEST 2: Bandwidth too low (40 kHz < 45 kHz)")
    print("Expected: Change Rc, Cc, Rload, or Rfb")
    print("=" * 60)

    result = plan_change(
        suggestion="Change 3dB Bandwidth. 3dB Bandwidth: > 45 kHz -> 40.00 kHz -> FAIL"
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 3: Gain too low
    print("\n" + "=" * 60)
    print("TEST 3: Gain too low")
    print("Expected: Change Rs1, Rs2, Rload, Rf, or Rfb")
    print("=" * 60)

    result = plan_change(
        suggestion="Change Midband Gain. Midband Gain: > 5 dB -> 3.5 dB -> FAIL"
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 4: THD too high
    print("\n" + "=" * 60)
    print("TEST 4: THD too high")
    print("Expected: Change Rs3 or enable a branch")
    print("=" * 60)

    result = plan_change(
        suggestion="Change THD. THD: < 1% -> 1.5% -> FAIL"
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 5: Transistor Vgs issue
    print("\n" + "=" * 60)
    print("TEST 5: Transistor Vgs too low")
    print("Expected: Change a resistor (NOT XQ1 Vgs directly)")
    print("=" * 60)

    result = plan_change(
        suggestion="Change XQ1 Vsg. XQ1 Vsg=0.5V<1.66V -> UNREALISTIC"
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 6: Resistor power issue
    print("\n" + "=" * 60)
    print("TEST 6: Resistor power exceeded")
    print("Expected: Change a resistor to reduce current")
    print("=" * 60)

    result = plan_change(
        suggestion="Change P(R10). P(R10)=0.2W>0.125W -> UNREALISTIC"
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 7: No changes needed
    print("\n" + "=" * 60)
    print("TEST 7: No changes needed")
    print("Expected: none")
    print("=" * 60)

    result = plan_change(
        suggestion="No changes needed."
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")

    # Test case 8: With current state
    print("\n" + "=" * 60)
    print("TEST 8: With current state (Rs1 already changed)")
    print("Expected: Different component than Rs1")
    print("=" * 60)

    current_state = {
        "Rs1": "150",  # Already changed from default
        "Rs2": "1",
        "Rs3": "1",
        "Rin": "10M",
        "Rfb": "22k",
        "Rf": "100k",
        "Rload": "470",
        "Rtail": "1k",
        "Rc": "10",
        "Cc": "47p"
    }

    result = plan_change(
        suggestion="Change Midband Gain. Midband Gain: > 5 dB -> 4.5 dB -> FAIL",
        current_state=current_state
    )
    parsed = parse_planner_result(result)
    print(f"\nResult: {result}")
    print(f"Parsed: {parsed}")