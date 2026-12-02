"""
Configuration constants for the circuit optimization system.
Optimization Goal: Minimize power consumption while meeting all specifications.
"""

from pathlib import Path

# Directory paths
WORKING_DIR = Path(__file__).parent.resolve()
TEMPLATE_DIR = WORKING_DIR / "templates"
SIMULATION_DIR = WORKING_DIR / "simulations"

# Ensure directories exist
TEMPLATE_DIR.mkdir(exist_ok=True)
SIMULATION_DIR.mkdir(exist_ok=True)

# LTspice executable path
LTSPICE_PATH = r"C:\Users\ascho\AppData\Local\Programs\ADI\LTspice\LTspice.exe"

# LLM configuration
LLM_MODEL = "ollama/qwen3-gpu"
LLM_BASE_URL = "http://localhost:11434"
LLM_CONTEXT_SIZE = 16384

# Optimization goal
OPTIMIZATION_GOAL = "minimum_power"  # Primary optimization target

# Simulation types
SIM_TYPES = ["op", "ac", "tran_large", "tran_small"]

# Design variables that the planner can modify
# Note: Rs1, Rs2, Rs3, Rin are shared by multiple physical resistors
DESIGN_VARIABLES = {
    "VCC1": "5",        # Input stage Vcc
    "VCC2": "5",        # Output stage Vcc
    "Rs1": "100",       # R1, R2 (input stage source resistors)
    "Rs2": "1",         # R16, R17 (second stage source resistors)
    "Rs3": "1",         # R3-R8, R19, R20 (output stage resistors - all same value)
    "Rin": "10M",       # R12, R13 (input bias resistors)
    "Rfb": "22k",       # R18 (feedback network)
    "Rf": "100k",       # R14 (feedback resistor)
    "Rload": "470",     # R10 (current mirror load)
    "Rtail": "1k",      # R9 (tail current resistor)
    "Rc": "10",         # R11 (compensation resistor)
    "Cc": "47p",        # C2 (compensation capacitor)
}

# Fixed components (agents cannot change these)
FIXED_COMPONENTS = ["C1", "C3", "V1", "V2", "R15"]

# Toggleable parallel branches (output stage)
# Each branch contains a resistor and transistor pair
# Disabling branches REDUCES power consumption
BRANCHES = {
    "branch1": ["R4", "XQ4"],
    "branch2": ["R5", "XQ5"],
    "branch3": ["R6", "XQ6"],
    "branch4": ["R7", "XQ7"],
    "branch5": ["R8", "XQ8"],
    "branch6": ["R19", "XQ13"],
    "branch7": ["R20", "XQ14"],
}

# Available component values (E24 series for resistors, common values for capacitors)
AVAILABLE_RESISTORS = [
    "1", "1.1", "1.2", "1.3", "1.5", "1.6", "1.8", "2", "2.2", "2.4", "2.7", "3",
    "3.3", "3.6", "3.9", "4.3", "4.7", "5.1", "5.6", "6.2", "6.8", "7.5", "8.2", "9.1",
    "10", "11", "12", "13", "15", "16", "18", "20", "22", "24", "27", "30",
    "33", "36", "39", "43", "47", "51", "56", "62", "68", "75", "82", "91",
    "100", "110", "120", "130", "150", "160", "180", "200", "220", "240", "270", "300",
    "330", "360", "390", "430", "470", "510", "560", "620", "680", "750", "820", "910",
    "1k", "1.1k", "1.2k", "1.3k", "1.5k", "1.6k", "1.8k", "2k", "2.2k", "2.4k", "2.7k", "3k",
    "3.3k", "3.6k", "3.9k", "4.3k", "4.7k", "5.1k", "5.6k", "6.2k", "6.8k", "7.5k", "8.2k", "9.1k",
    "10k", "11k", "12k", "13k", "15k", "16k", "18k", "20k", "22k", "24k", "27k", "30k",
    "33k", "36k", "39k", "43k", "47k", "51k", "56k", "62k", "68k", "75k", "82k", "91k",
    "100k", "110k", "120k", "130k", "150k", "160k", "180k", "200k", "220k", "240k", "270k", "300k",
    "330k", "360k", "390k", "430k", "470k", "510k", "560k", "620k", "680k", "750k", "820k", "910k",
    "1M", "1.1M", "1.2M", "1.3M", "1.5M", "1.6M", "1.8M", "2M", "2.2M", "2.4M", "2.7M", "3M",
    "3.3M", "3.6M", "3.9M", "4.3M", "4.7M", "5.1M", "5.6M", "6.2M", "6.8M", "7.5M", "8.2M", "9.1M",
    "10M",
]

AVAILABLE_CAPACITORS = [
    "1p", "2.2p", "4.7p", "10p", "22p", "47p", "100p", "220p", "470p",
    "1n", "2.2n", "4.7n", "10n", "22n", "47n", "100n", "220n", "470n",
    "1u", "2.2u", "4.7u", "10u", "22u", "47u", "100u", "220u", "470u",
    "1m", "2.2m", "4.7m", "10m",
]

# Operating point limits
MAX_RESISTOR_POWER = 0.125  # 1/8 W resistors
NMOS_VTH = 1.69  # NX7002AK threshold voltage
PMOS_VTH = 1.66  # BSS84AK threshold voltage (absolute value)

# Components that affect power consumption (for planner to use when reducing power)
# Higher resistance = lower current = lower power
# Disabling branches = fewer transistors = lower power
POWER_REDUCTION_COMPONENTS = [
    "Rs1",      # Increase to reduce input stage current
    "Rs2",      # Increase to reduce second stage current
    "Rs3",      # Increase to reduce output stage current per branch
    "Rload",    # Increase to reduce current mirror current
    "Rtail",    # Increase to reduce tail current
    "branch1",  # Disable to remove output transistor
    "branch2",  # Disable to remove output transistor
    "branch3",  # Disable to remove output transistor
    "branch4",  # Disable to remove output transistor
    "branch5",  # Disable to remove output transistor
    "branch6",  # Disable to remove output transistor
    "branch7",  # Disable to remove output transistor
]

# Mapping: which design variables affect which specs/parameters
COMPONENT_EFFECTS = {
    "bandwidth": ["Rc", "Cc", "Rload", "Rfb"],
    "gain": ["Rs1", "Rs2", "Rload", "Rf", "Rfb"],
    "Vgs": ["Rs1", "Rs2", "Rload", "Rtail", "Rs3"],
    "Vdg": ["Rs1", "Rs2", "Rload", "Rtail", "Rs3"],
    "Vsg": ["Rs1", "Rs2", "Rload", "Rtail, "Rs3"],
    "Vgd": ["Rs1", "Rs2", "Rload", "Rtail", "Rs3"],
    "power": POWER_REDUCTION_COMPONENTS,
    "THD": ["Rs3", "branch1", "branch2", "branch3", "branch4", "branch5", "branch6", "branch7"],
    "swing": ["Rs3", "branch1", "branch2", "branch3", "branch4", "branch5", "branch6", "branch7"],
    "phase_margin": ["Rc", "Cc"],
}

# Transistor definitions for operating point agent
TRANSISTORS = {
    "XQ1": "PMOS",   # Input diff pair
    "XQ2": "PMOS",   # Input diff pair
    "XQ3": "PMOS",   # Output stage (always on)
    "XQ4": "PMOS",   # Output stage (branch1)
    "XQ5": "PMOS",   # Output stage (branch2)
    "XQ6": "PMOS",   # Output stage (branch3)
    "XQ7": "PMOS",   # Output stage (branch4)
    "XQ8": "PMOS",   # Output stage (branch5)
    "XQ9": "NMOS",   # Second stage
    "XQ10": "NMOS",  # Second stage
    "XQ11": "NMOS",  # Current mirror
    "XQ12": "NMOS",  # Current mirror
    "XQ13": "PMOS",  # Output stage (branch6)
    "XQ14": "PMOS",  # Output stage (branch7)
}