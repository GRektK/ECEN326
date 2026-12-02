"""
Simulation Agent - Executes circuit changes and runs simulations.
"""

from crewai import Agent, Task, Crew, Process, LLM

from config import LLM_MODEL, LLM_BASE_URL, LLM_CONTEXT_SIZE
from tools import modify_netlist, toggle_branch, run_simulation


def create_llm():
    return LLM(
        model=LLM_MODEL,
        base_url=LLM_BASE_URL,
        context_window_size=LLM_CONTEXT_SIZE,
        extra_body={"think": False}
    )


def create_simulation_agent():
    llm = create_llm()
    
    return Agent(
        role="Circuit Simulation Engineer",
        goal="Execute circuit changes and run simulations",
        backstory="""You execute circuit changes and run simulations. Use the tools provided.

Rules:
- Use Modify Netlist for component value changes like "R1=3.3k"
- Use Toggle Branch for enabling/disabling branches like "enable branch1"
- Use Run Simulation to simulate and get results
- Report the complete output from every tool you call

/no_think""",
        tools=[modify_netlist, toggle_branch, run_simulation],
        llm=llm,
        verbose=True,
        max_iter=5
    )


def run_simulation_task(request: str) -> str:
    """
    Run a simulation task.
    
    Args:
        request: What to do, e.g., "Set R1=3.3k and simulate"
    
    Returns:
        Simulation results.
    """
    agent = create_simulation_agent()
    
    task = Task(
        description=f"{request} /no_think",
        expected_output="The complete output from every tool called.",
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


if __name__ == "__main__":
    print("=" * 60)
    print("SIMULATION AGENT TEST")
    print("=" * 60)
    
    request = "Set R1=3.3k, then run simulation"
    
    print(f"\nRequest: {request}\n")
    result = run_simulation_task(request)
    
    print("\n" + "=" * 60)
    print("RESULT:")
    print("=" * 60)
    print(result)