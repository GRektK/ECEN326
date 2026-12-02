"""
Verification Agent - Compares simulation results against specifications.
"""

from crewai import Agent, Task, Crew, Process, LLM

from config import LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def create_verification_agent():
    llm = create_llm()
    
    return Agent(
        role="Circuit Verification Engineer",
        goal="Check if each specification is PASS or FAIL",
        backstory="""You check numbers against limits.

Rules:
- "> X" means the number must be GREATER than X
- "< X" means the number must be LESS than X

Unit conversions:
- 1 MHz = 1000 kHz
- 850 kHz = 0.85 MHz
- So 850 kHz > 1 MHz? NO, 0.85 < 1 → FAIL

Examples:
- 48 > 45? YES → PASS
- 56 < 55? NO, 56 is bigger than 55 → FAIL
- 850 kHz > 1 MHz? NO, 850 kHz = 0.85 MHz, 0.85 < 1 → FAIL
- 850 kHz < 10 MHz? YES, 0.85 < 10 → PASS
- 5.05 > 5? YES → PASS
- 4.9 > 5? NO → FAIL
- 0.08 < 0.1? YES → PASS

/no_think""",
        llm=llm,
        verbose=True,
        max_iter=3
    )


def verify_results(
    specs: str,
    current_results: str
) -> str:
    """
    Verify simulation results against specifications.
    
    Args:
        specs: Design specifications
        current_results: Current simulation results
    
    Returns:
        List of specs with PASS/FAIL.
    """
    agent = create_verification_agent()
    
    task = Task(
        description=f"""Check each spec against the results.

SPECS:
{specs}

RESULTS:
{current_results}

For each spec, write: [spec] → [value] → PASS or FAIL

Remember: 1 MHz = 1000 kHz. Convert units before comparing.

/no_think""",
        expected_output="List of specs with PASS or FAIL",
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


def parse_verification_result(result: str) -> dict:
    """
    Parse the verification result into structured data.
    Counts PASS/FAIL in Python.
    """
    import re
    
    parsed = {
        "pass_count": 0,
        "fail_count": 0,
        "total_specs": 0,
        "all_pass": False,
        "specs": [],
        "first_fail": None
    }
    
    # Extract individual spec results
    spec_pattern = re.findall(r'-\s*(.+?)\s*→\s*(.+?)\s*→\s*(PASS|FAIL)', result, re.IGNORECASE)
    
    for spec, value, status in spec_pattern:
        # Skip template lines like "[spec]"
        if '[spec]' in spec.lower() or '[value]' in value.lower():
            continue
            
        status_upper = status.upper()
        parsed["specs"].append({
            "spec": spec.strip(),
            "value": value.strip(),
            "status": status_upper
        })
        
        if status_upper == "PASS":
            parsed["pass_count"] += 1
        else:
            parsed["fail_count"] += 1
            if parsed["first_fail"] is None:
                parsed["first_fail"] = f"{spec.strip()} → {value.strip()} → FAIL"
    
    parsed["total_specs"] = len(parsed["specs"])
    parsed["all_pass"] = (parsed["fail_count"] == 0 and parsed["total_specs"] > 0)
    
    return parsed


if __name__ == "__main__":
    print("=" * 60)
    print("VERIFICATION AGENT STRESS TEST")
    print("=" * 60)
    
    specs = """
    - V(vout) DC: > 2 V
    - V(vout) DC: < 3 V
    - Power dissipation: < 3 mW
    - Midband Gain: > 20 dB
    - Midband Gain: < 24 dB
    - 3dB Bandwidth: > 1 MHz
    - 3dB Bandwidth: < 10 MHz
    - Phase Margin: > 60 deg
    - THD (large signal): < 0.3%
    - THD (small signal): < 0.1%
    - V(vout) Peak-to-Peak (large): > 1.5 V
    - V(vout) Peak-to-Peak (large): < 2 V
    - Avg Power (large signal): < 50 mW
    - Avg Power (small signal): < 1 mW
    """
    
    current_results = """
=== OP ===
  V(vin): 5
  V(vout): 2.45
  V(vbias): 1.2
  I(R1): 0.00045
  I(R2): 0.00032
  I(V1): -0.00077
  Power dissipation: 3.85 mW

=== AC ===
  Midband Gain (10kHz): 25.3 dB
  Midband Phase: -67.2 deg
  3dB Bandwidth: 850.000 kHz
  Phase Margin: 52.00 deg
  Gain at 1MHz: 18.2 dB
  Gain at 10MHz: -5.3 dB

=== TRAN_LARGE ===
  V(vout) Peak-to-Peak: 1.25 V
  Avg Power (source): 12.5 mW
  THD: 0.45%
  Rise time: 1.2 us
  Settling time: 4.5 us

=== TRAN_SMALL ===
  V(vout) Peak-to-Peak: 0.125 V
  Avg Power (source): 1.25 mW
  THD: 0.08%
  Rise time: 1.1 us
  Settling time: 4.2 us
"""
    
    print(f"\nSpecs:\n{specs}")
    print(f"\nCurrent results:\n{current_results}")
    print("-" * 60)
    
    result = verify_results(
        specs=specs,
        current_results=current_results
    )
    
    print("\n" + "=" * 60)
    print("RAW RESULT:")
    print("=" * 60)
    print(result)
    
    print("\n" + "=" * 60)
    print("PARSED RESULT:")
    print("=" * 60)
    parsed = parse_verification_result(result)
    print(f"Pass count: {parsed['pass_count']} of {parsed['total_specs']}")
    print(f"Fail count: {parsed['fail_count']}")
    print(f"All pass: {parsed['all_pass']}")
    print(f"First fail: {parsed['first_fail']}")
    print(f"\nSpecs:")
    for s in parsed["specs"]:
        print(f"  {s['spec']} → {s['value']} → {s['status']}")
    
    print("\n" + "=" * 60)
    print("EXPECTED: 7 PASS, 7 FAIL")
    print("=" * 60)