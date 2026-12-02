"""
Operating Point Agent - Checks if component operating points are realistic.
"""

import re
from crewai import Agent, Task, Crew, Process, LLM

from config import (
    LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE,
    MAX_RESISTOR_POWER, NMOS_VTH, PMOS_VTH, TRANSISTORS
)


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def create_operating_point_agent():
    llm = create_llm()

    return Agent(
        role="Operating Point Checker",
        goal="Check if component operating points are within safe limits",
        backstory=f"""You check if circuit operating points are safe.

Rules for resistors:
- Power must be < {MAX_RESISTOR_POWER} W
- Power P = I² × R

Rules for NMOS transistors (NX7002AK, saturation region):
- Vgs > {NMOS_VTH} V (gate must be above source by more than Vth)
- Vdg > -{NMOS_VTH} V (drain-gate voltage check)
- If either condition fails, transistor is NOT in saturation

Rules for PMOS transistors (BSS84AK, saturation region):
- Vsg > {PMOS_VTH} V (source must be above gate by more than |Vth|)
- Vgd > -{PMOS_VTH} V (gate-drain voltage check)
- If either condition fails, transistor is NOT in saturation

Output format:
- If ALL components are safe: "REALISTIC"
- If ANY component exceeds limits: "UNREALISTIC - [reason]"

Examples:
- REALISTIC
- UNREALISTIC - P(R10)=0.33W>{MAX_RESISTOR_POWER}W
- UNREALISTIC - XQ9 Vgs=0.3V<{NMOS_VTH}V (cutoff)
- UNREALISTIC - XQ9 Vdg=-2.0V<-{NMOS_VTH}V (triode)
- UNREALISTIC - XQ1 Vsg=0.3V<{PMOS_VTH}V (cutoff)
- UNREALISTIC - XQ1 Vgd=-2.0V<-{PMOS_VTH}V (triode)

/no_think""",
        llm=llm,
        verbose=True,
        max_iter=3
    )


def check_operating_point(op_results: str, component_values: dict = None, transistors: dict = None) -> str:
    """
    Check if operating points are within safe limits using LLM agent.

    Args:
        op_results: OP simulation results string
        component_values: Optional dict of resistor values like {"R1": 1000, "R10": 470}
        transistors: Optional dict of transistor types like {"XQ1": "PMOS", "XQ9": "NMOS"}

    Returns:
        Agent response: "REALISTIC" or "UNREALISTIC - ..."
    """
    agent = create_operating_point_agent()

    # Use defaults from config if not provided
    if transistors is None:
        transistors = TRANSISTORS

    # Build component info string
    component_info = ""
    if component_values:
        component_info = "\nRESISTOR VALUES:\n"
        for comp, val in component_values.items():
            if comp.upper().startswith('R'):
                component_info += f"  {comp} = {val} ohms\n"

    transistor_info = ""
    if transistors:
        transistor_info = "\nTRANSISTOR TYPES:\n"
        for name, ttype in transistors.items():
            transistor_info += f"  {name} = {ttype}\n"

    task = Task(
        description=f"""Check if the operating points are within safe limits.

OPERATING POINT RESULTS:
{op_results}
{component_info}
{transistor_info}

LIMITS:
- Resistor power: < {MAX_RESISTOR_POWER} W (calculate P = I² × R)
- NMOS (NX7002AK) saturation: Vgs > {NMOS_VTH} V AND Vdg > -{NMOS_VTH} V
- PMOS (BSS84AK) saturation: Vsg > {PMOS_VTH} V AND Vgd > -{PMOS_VTH} V

Check each component:
1. For resistors: P = I² × R. Is P > {MAX_RESISTOR_POWER} W?
2. For NMOS (XQ9, XQ10, XQ11, XQ12): Is Vgs < {NMOS_VTH}V? Is Vdg < -{NMOS_VTH}V?
3. For PMOS (XQ1, XQ2, XQ3-XQ8, XQ13, XQ14): Is Vsg < {PMOS_VTH}V? Is Vgd < -{PMOS_VTH}V?

If ALL safe, output: REALISTIC
If ANY unsafe, output: UNREALISTIC - [specific reason]

/no_think""",
        expected_output="REALISTIC or UNREALISTIC - [specific reason]",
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


def parse_operating_point_result(result: str) -> dict:
    """
    Parse the operating point check result into structured data.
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


if __name__ == "__main__":
    print("=" * 60)
    print("OPERATING POINT AGENT TEST")
    print("=" * 60)

    # Test case 1: Safe operating point (NMOS in saturation)
    print("\n" + "=" * 60)
    print("TEST 1: NMOS in saturation (safe)")
    print("=" * 60)

    op_results_safe = """
=== OP ===
  V(vdd): 5.0
  V(12): 2.5
  V(6): 1.0
  I(R10): 0.005
  I(XQ11): 0.001
  I(XQ12): 0.001
"""
    # XQ11/XQ12 are NMOS current mirror
    # Vgs = V(12) - 0 = 2.5V > 1.69V ✓
    # Vdg = V(12) - V(12) = 0V > -1.69V ✓

    component_values_safe = {"R10": 470}
    transistors_safe = {"XQ11": "NMOS", "XQ12": "NMOS"}

    result = check_operating_point(op_results_safe, component_values_safe, transistors_safe)
    parsed = parse_operating_point_result(result)
    print(f"\nResult: {parsed['message']}")
    print(f"Realistic: {parsed['realistic']}")

    # Test case 2: NMOS in cutoff
    print("\n" + "=" * 60)
    print("TEST 2: NMOS in cutoff (Vgs too low)")
    print("=" * 60)

    op_results_cutoff = """
=== OP ===
  V(vdd): 5.0
  V(12): 1.0
  V(6): 0.5
  I(R10): 0.001
  I(XQ11): 0.0001
"""
    # XQ11 is NMOS
    # Vgs = V(12) - 0 = 1.0V < 1.69V ✗ (cutoff)

    transistors_cutoff = {"XQ11": "NMOS"}

    result = check_operating_point(op_results_cutoff, {"R10": 470}, transistors_cutoff)
    parsed = parse_operating_point_result(result)
    print(f"\nResult: {parsed['message']}")
    print(f"Realistic: {parsed['realistic']}")

    # Test case 3: NMOS in triode (Vdg too negative)
    print("\n" + "=" * 60)
    print("TEST 3: NMOS in triode (Vdg too negative)")
    print("=" * 60)

    op_results_triode = """
=== OP ===
  V(vdd): 5.0
  V(1): 4.5
  V(3): 2.0
  V(18): 2.2
  I(XQ9): 0.002
"""
    # XQ9 is NMOS, gate at V(18)=2.2V, source at V(3)=2.0V, drain at V(1)=4.5V
    # Vgs = 2.2 - 2.0 = 0.2V < 1.69V ✗ (cutoff)

    transistors_triode = {"XQ9": "NMOS"}

    result = check_operating_point(op_results_triode, {"R10": 470}, transistors_triode)
    parsed = parse_operating_point_result(result)
    print(f"\nResult: {parsed['message']}")
    print(f"Realistic: {parsed['realistic']}")

    # Test case 4: Resistor power exceeded
    print("\n" + "=" * 60)
    print("TEST 4: Resistor power exceeded")
    print("=" * 60)

    op_results_power = """
=== OP ===
  V(vcc1): 5.0
  V(12): 2.5
  I(R10): 0.02
"""
    # P = 0.02² × 470 = 0.188W > 0.125W ✗

    component_values_power = {"R10": 470}

    result = check_operating_point(op_results_power, component_values_power)
    parsed = parse_operating_point_result(result)
    print(f"\nResult: {parsed['message']}")
    print(f"Realistic: {parsed['realistic']}")

    # Test case 5: PMOS in saturation (safe)
    print("\n" + "=" * 60)
    print("TEST 5: PMOS in saturation (safe)")
    print("=" * 60)

    op_results_pmos = """
=== OP ===
  V(vcc1): 5.0
  V(5): 3.0
  V(21): 4.5
  V(1): 2.0
  I(XQ1): -0.001
"""
    # XQ1 is PMOS, gate at V(5)=3.0V, source at V(21)=4.5V, drain at V(1)=2.0V
    # Vsg = 4.5 - 3.0 = 1.5V < 1.66V ✗ (cutoff - close but fails)

    transistors_pmos = {"XQ1": "PMOS"}

    result = check_operating_point(op_results_pmos, {"R1": 100}, transistors_pmos)
    parsed = parse_operating_point_result(result)
    print(f"\nResult: {parsed['message']}")
    print(f"Realistic: {parsed['realistic']}")

    # Test case 6: PMOS properly in saturation
    print("\n" + "=" * 60)
    print("TEST 6: PMOS properly in saturation")
    print("=" * 60)

    op_results_pmos_good = """
=== OP ===
  V(vcc1): 5.0
  V(5): 2.5
  V(21): 4.8
  V(1): 2.0
  I(XQ1): -0.002
"""
    # XQ1 is PMOS, gate at V(5)=2.5V, source at V(21)=4.8V, drain at V(1)=2.0V
    # Vsg = 4.8 - 2.5 = 2.3V > 1.66V ✓
    # Vgd = 2.5 - 2.0 = 0.5V > -1.66V ✓

    result = check_operating_point(op_results_pmos_good, {"R1": 100}, transistors_pmos)
    parsed = parse_operating_point_result(result)
    print(f"\nResult: {parsed['message']}")
    print(f"Realistic: {parsed['realistic']}")