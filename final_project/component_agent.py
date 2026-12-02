"""
Component Agent - Checks if component values are available/realistic.
"""

import re
from crewai import Agent, Task, Crew, Process, LLM

from config import (
    LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE,
    AVAILABLE_RESISTORS, AVAILABLE_CAPACITORS, BRANCHES, DESIGN_VARIABLES
)


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def create_component_agent():
    llm = create_llm()

    return Agent(
        role="Component Value Checker",
        goal="Check if component values are in the available list",
        backstory="""You check if component values are available.

You will be given:
1. A component change like "Rs1=3.3k" or "Rc=22"
2. A list of available values

Your job: Check if the value is in the available list.

Output format:
- If value IS in list: "REALISTIC"
- If value is NOT in list: "UNREALISTIC - [component]=[value] not available"

Examples:
- Rs1=3.3k with list containing "3.3k" → REALISTIC
- Rs2=3.15k with list NOT containing "3.15k" → UNREALISTIC - Rs2=3.15k not available

/no_think""",
        llm=llm,
        verbose=True,
        max_iter=3
    )


def get_available_list(component: str) -> list:
    """Get the appropriate available values list based on component type."""
    component = component.upper()

    # Check if it's a design variable
    if component in [k.upper() for k in DESIGN_VARIABLES.keys()]:
        # Rs1, Rs2, Rs3, Rin, Rload, Rtail, Rfb, Rf, Rc are resistors
        if component.startswith('R'):
            return AVAILABLE_RESISTORS
        # Cc is a capacitor
        elif component.startswith('C'):
            return AVAILABLE_CAPACITORS

    # Direct component reference
    if component.startswith('R'):
        return AVAILABLE_RESISTORS
    elif component.startswith('C'):
        return AVAILABLE_CAPACITORS
    else:
        return []


def is_branch_toggle(change: str) -> bool:
    """Check if the change is a branch toggle."""
    change_lower = change.strip().lower()
    return change_lower.startswith("enable ") or change_lower.startswith("disable ")


def check_branch_toggle(change: str) -> str:
    """
    Check if a branch toggle is valid.

    Args:
        change: Branch toggle string like "enable branch1" or "disable branch1"

    Returns:
        "REALISTIC" if valid branch, "UNREALISTIC - ..." if invalid
    """
    change_lower = change.strip().lower()

    # Extract branch name
    match = re.match(r'^(enable|disable)\s+(\S+)$', change_lower)
    if not match:
        return f"UNREALISTIC - Cannot parse branch toggle: {change}"

    branch_name = match.group(2)

    # Check if branch exists
    if branch_name in BRANCHES:
        return "REALISTIC"
    else:
        available_branches = ", ".join(BRANCHES.keys())
        return f"UNREALISTIC - {branch_name} not a valid branch. Available: {available_branches}"


def check_component(change: str) -> str:
    """
    Check if a component change uses an available value using LLM agent.
    Handles both component value changes and branch toggles.

    Args:
        change: Component change string like "Rs1=3.3k", "Cc=47p",
                or branch toggle like "enable branch1"

    Returns:
        Agent response: "REALISTIC" or "UNREALISTIC - ..."
    """
    # Handle branch toggles separately (no LLM needed)
    if is_branch_toggle(change):
        return check_branch_toggle(change)

    # Parse component name - handle design variables like Rs1, Rs2, Rs3, Rin, etc.
    match = re.match(r'^(\w+)\s*=\s*(.+)$', change.strip(), re.IGNORECASE)
    if not match:
        return f"UNREALISTIC - Cannot parse: {change}"

    component = match.group(1)
    value = match.group(2).strip()

    # Get available values
    available = get_available_list(component)
    if not available:
        return f"UNREALISTIC - Unknown component type: {component}"

    # Format available list for agent (show subset to avoid token limit)
    available_str = ", ".join(available[:30]) + "..." if len(available) > 30 else ", ".join(available)

    agent = create_component_agent()

    task = Task(
        description=f"""Check if this component value is available.

COMPONENT CHANGE: {change}

AVAILABLE VALUES:
{available_str}

Is "{value}" in the available list above?

If YES, output: REALISTIC
If NO, output: UNREALISTIC - {component}={value} not available

/no_think""",
        expected_output="REALISTIC or UNREALISTIC - [component]=[value] not available",
        agent=agent
    )

    crew = Crew(
        agents=[agent],
        tasks=[task],
        process=Process.sequential,
        verbose=True,
        max_rpm=10
    )

    return str(crew.kickoff())


def parse_component_result(result: str) -> dict:
    """
    Parse the component check result into structured data.
    """
    parsed = {
        "realistic": False,
        "message": result.strip()
    }

    if "REALISTIC" in result.upper():
        if "UNREALISTIC" in result.upper():
            parsed["realistic"] = False
        else:
            parsed["realistic"] = True

    return parsed


def value_to_numeric(value: str) -> float:
    """Convert a value string to numeric (base units)."""
    value = value.strip().lower()

    multipliers = {
        'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'm': 1e-3,
        'k': 1e3, 'meg': 1e6
    }

    # Handle formats like "3k3" -> 3.3k
    match = re.match(r'^(\d+)([knupm])(\d+)$', value, re.IGNORECASE)
    if match:
        whole = match.group(1)
        unit = match.group(2).lower()
        frac = match.group(3)
        return float(f"{whole}.{frac}") * multipliers.get(unit, 1)

    # Handle standard formats like "3.3k", "47p", "10M"
    match = re.match(r'^([\d.]+)\s*([a-zA-Z]*)$', value)
    if match:
        num = float(match.group(1))
        unit = match.group(2).lower()
        return num * multipliers.get(unit, 1)

    # Handle M for Mega
    match = re.match(r'^([\d.]+)\s*M$', value)
    if match:
        return float(match.group(1)) * 1e6

    return None


def find_nearest_available(component: str, value: str) -> list:
    """Find the nearest available values to a given value."""
    available = get_available_list(component)

    if not available:
        return []

    numeric_value = value_to_numeric(value)
    if numeric_value is None:
        return available[:5]

    available_numeric = []
    for v in available:
        num = value_to_numeric(v)
        if num is not None:
            available_numeric.append((v, num, abs(num - numeric_value)))

    available_numeric.sort(key=lambda x: x[2])

    return [v[0] for v in available_numeric[:3]]


if __name__ == "__main__":
    print("=" * 60)
    print("COMPONENT AGENT TEST")
    print("=" * 60)

    # Test cases - mix of design variables, components, and branch toggles
    test_changes = [
        "Rs1=100",          # REALISTIC (E24 value, design variable)
        "Rs2=3.15",         # UNREALISTIC (not E24)
        "Rs3=1",            # REALISTIC
        "Rin=10M",          # REALISTIC
        "Rfb=22k",          # REALISTIC
        "Rc=15",            # REALISTIC
        "Cc=47p",           # REALISTIC
        "Cc=35p",           # UNREALISTIC
        "enable branch1",   # REALISTIC (valid branch)
        "disable branch3",  # REALISTIC (valid branch)
        "enable branch99",  # UNREALISTIC (invalid branch)
    ]

    for change in test_changes:
        print(f"\n{'=' * 60}")
        print(f"Testing: {change}")
        print("=" * 60)

        result = check_component(change)
        parsed = parse_component_result(result)

        print(f"\nResult: {parsed['message']}")
        print(f"Realistic: {parsed['realistic']}")

        # Show nearest available for unrealistic component values
        if not parsed["realistic"] and not is_branch_toggle(change):
            match = re.match(r'^(\w+)\s*=\s*(.+)$', change, re.IGNORECASE)
            if match:
                component = match.group(1)
                value = match.group(2).strip()
                nearest = find_nearest_available(component, value)
                if nearest:
                    print(f"Nearest available: {', '.join(nearest)}")
