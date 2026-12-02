"""
Decision Agent - Makes ACCEPT/REJECT decision based on all checks.
Optimization Goal: Minimize power consumption while meeting all specifications.
"""

from crewai import Agent, Task, Crew, Process, LLM

from config import LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE, POWER_REDUCTION_COMPONENTS


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def create_decision_agent():
    llm = create_llm()

    # Build power reduction hint
    power_components = ", ".join(POWER_REDUCTION_COMPONENTS[:5])

    return Agent(
        role="Design Decision Maker",
        goal="Decide whether to ACCEPT or REJECT a design change, then suggest next change to reduce power",
        backstory=f"""You make ACCEPT or REJECT decisions for circuit design changes.
The optimization goal is MINIMUM POWER CONSUMPTION while meeting all specifications.

Rules:
1. If component check is UNREALISTIC -> REJECT
2. If operating point check is UNREALISTIC -> REJECT
3. If pass_count >= previous_pass_count -> ACCEPT
4. If pass_count < previous_pass_count -> REJECT

REASON examples:
- "All specs met"
- "Specs improved (3->4)"
- "Same specs met (3/4)"
- "Specs regressed (3->2)"
- "Unrealistic component value"
- "Unrealistic operating point"

SUGGESTION rules (pick highest priority that applies):
1. If component UNREALISTIC -> "Change [component]. [component]=[value] -> UNREALISTIC"
2. If operating point UNREALISTIC -> "Change [component] [Vgs or Vdg or Vsg or P]. [details] -> UNREALISTIC"
3. If any spec FAIL -> "Change [parameter]. [first failed spec]"
4. If all specs PASS and all REALISTIC -> "Reduce power. Increase {power_components} or disable a branch"

NEVER say "No changes needed." - always suggest reducing power if everything else is good.

/no_think""",
        llm=llm,
        verbose=True,
        max_iter=3
    )


def make_decision(
    pass_count: int,
    fail_count: int,
    total_specs: int,
    previous_pass_count: int,
    first_fail: str,
    component_check: str,
    operating_point_check: str
) -> str:
    """
    Make ACCEPT/REJECT decision based on all checks.
    """
    agent = create_decision_agent()

    # Format first_fail - replace unicode arrows
    first_fail_str = first_fail.replace('→', '->') if first_fail else "None"
    component_check = component_check.replace('→', '->')
    operating_point_check = operating_point_check.replace('→', '->')

    # Build power reduction hint
    power_components = ", ".join(POWER_REDUCTION_COMPONENTS[:5])

    task = Task(
        description=f"""Make a decision on this design change.

VERIFICATION RESULTS:
- Specs passed: {pass_count} of {total_specs}
- Specs failed: {fail_count}
- Previous pass count: {previous_pass_count}
- First failed spec: {first_fail_str}

COMPONENT CHECK: {component_check}

OPERATING POINT CHECK: {operating_point_check}

DECISION rules:
1. If component check contains "UNREALISTIC" -> REJECT
2. If operating point check contains "UNREALISTIC" -> REJECT
3. If {pass_count} > {previous_pass_count} -> ACCEPT
4. If {pass_count} == {previous_pass_count} -> ACCEPT
5. If {pass_count} < {previous_pass_count} -> REJECT

REASON rules:
1. If component UNREALISTIC -> "Unrealistic component value"
2. If operating point UNREALISTIC -> "Unrealistic operating point"
3. If {pass_count} == {total_specs} -> "All specs met"
4. If {pass_count} > {previous_pass_count} -> "Specs improved ({previous_pass_count}->{pass_count})"
5. If {pass_count} == {previous_pass_count} -> "Same specs met ({pass_count}/{total_specs})"
6. If {pass_count} < {previous_pass_count} -> "Specs regressed ({previous_pass_count}->{pass_count})"

SUGGESTION rules (pick highest priority that applies):
1. If component UNREALISTIC -> "Change [component]. [details] -> UNREALISTIC"
2. If operating point UNREALISTIC -> "Change [component] [Vgs or Vdg or Vsg or P]. [details] -> UNREALISTIC"
3. If first failed spec is NOT None -> "Change [parameter]. [first failed spec]"
4. If first failed spec IS None (all pass) -> "Reduce power. Increase {power_components} or disable a branch"

NEVER output "No changes needed." - if all specs pass, suggest reducing power.

Output format:
DECISION: ACCEPT or REJECT
REASON: [short reason]
SUGGESTION: [one of the options above]

/no_think""",
        expected_output="DECISION, REASON, and SUGGESTION",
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


def parse_decision_result(result: str) -> dict:
    """
    Parse the decision result into structured data.
    """
    import re

    parsed = {
        "decision": None,
        "reason": None,
        "suggestion": None
    }

    # Extract DECISION
    match = re.search(r'DECISION:\s*(ACCEPT|REJECT)', result, re.IGNORECASE)
    if match:
        parsed["decision"] = match.group(1).upper()

    # Extract REASON
    match = re.search(r'REASON:\s*(.+?)(?:\n|$)', result, re.IGNORECASE)
    if match:
        parsed["reason"] = match.group(1).strip()

    # Extract SUGGESTION
    match = re.search(r'SUGGESTION:\s*(.+?)(?:\n|$)', result, re.IGNORECASE)
    if match:
        parsed["suggestion"] = match.group(1).strip()

    return parsed


if __name__ == "__main__":
    print("=" * 60)
    print("DECISION AGENT TEST - POWER OPTIMIZATION")
    print("=" * 60)

    # Test case 1: All specs pass - should suggest reducing power
    print("\n" + "=" * 60)
    print("TEST 1: All specs pass - should suggest REDUCING POWER")
    print("=" * 60)

    result = make_decision(
        pass_count=4,
        fail_count=0,
        total_specs=4,
        previous_pass_count=3,
        first_fail=None,
        component_check="REALISTIC",
        operating_point_check="REALISTIC"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")

    # Test case 2: Unrealistic component
    print("\n" + "=" * 60)
    print("TEST 2: Unrealistic component")
    print("=" * 60)

    result = make_decision(
        pass_count=4,
        fail_count=0,
        total_specs=4,
        previous_pass_count=3,
        first_fail=None,
        component_check="UNREALISTIC - Rs1=3.15k not available",
        operating_point_check="REALISTIC"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")

    # Test case 3: Same pass count with failures
    print("\n" + "=" * 60)
    print("TEST 3: Same pass count with failures - should suggest fixing spec")
    print("=" * 60)

    result = make_decision(
        pass_count=3,
        fail_count=1,
        total_specs=4,
        previous_pass_count=3,
        first_fail="3dB Bandwidth: < 55 kHz -> 56.00 kHz -> FAIL",
        component_check="REALISTIC",
        operating_point_check="REALISTIC"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")

    # Test case 4: Specs regressed
    print("\n" + "=" * 60)
    print("TEST 4: Specs regressed")
    print("=" * 60)

    result = make_decision(
        pass_count=2,
        fail_count=2,
        total_specs=4,
        previous_pass_count=3,
        first_fail="Midband Gain: > 5 dB -> 4.5 dB -> FAIL",
        component_check="REALISTIC",
        operating_point_check="REALISTIC"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")

    # Test case 5: Unrealistic PMOS operating point
    print("\n" + "=" * 60)
    print("TEST 5: Unrealistic PMOS operating point")
    print("=" * 60)

    result = make_decision(
        pass_count=3,
        fail_count=1,
        total_specs=4,
        previous_pass_count=3,
        first_fail="Midband Gain: > 5 dB -> 4.5 dB -> FAIL",
        component_check="REALISTIC",
        operating_point_check="UNREALISTIC - XQ1 Vsg=0.5V<1.66V (cutoff)"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")

    # Test case 6: Resistor power exceeded
    print("\n" + "=" * 60)
    print("TEST 6: Resistor power exceeded")
    print("=" * 60)

    result = make_decision(
        pass_count=4,
        fail_count=0,
        total_specs=4,
        previous_pass_count=3,
        first_fail=None,
        component_check="REALISTIC",
        operating_point_check="UNREALISTIC - P(R10)=0.2W>0.125W"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")

    # Test case 7: All specs already passed before, still passing - reduce power
    print("\n" + "=" * 60)
    print("TEST 7: All specs passed, same as before - should suggest REDUCING POWER")
    print("=" * 60)

    result = make_decision(
        pass_count=4,
        fail_count=0,
        total_specs=4,
        previous_pass_count=4,
        first_fail=None,
        component_check="REALISTIC",
        operating_point_check="REALISTIC"
    )
    parsed = parse_decision_result(result)
    print(f"\nDecision: {parsed['decision']}")
    print(f"Reason: {parsed['reason']}")
    print(f"Suggestion: {parsed['suggestion']}")