"""Optimization solvers: CP-SAT (R2), Genetic Algorithm (R3), Local Search & MRV (R4), C++ bridge."""

from .cpsat_solver import solve_cpsat
from .ga_solver import solve_ga, solve_ga_multirun
from .local_search import solve_backtracking_mrv, solve_hill_climbing
from .cpp_bridge import solve_cpp_legacy

__all__ = [
    "solve_cpsat",
    "solve_ga",
    "solve_ga_multirun",
    "solve_hill_climbing",
    "solve_backtracking_mrv",
    "solve_cpp_legacy",
]
