"""Unified benchmark & leaderboard comparing all methods under identical validator and time limit."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .llm.explainer import apply_change_and_reschedule, solve_llm_direct
from .schema import normalize_instance
from .solvers.cpp_bridge import solve_cpp_legacy
from .solvers.cpsat_solver import solve_cpsat
from .solvers.ga_solver import solve_ga_multirun
from .solvers.local_search import solve_backtracking_mrv, solve_hill_climbing


def run_benchmark(
    instance: Dict[str, Any],
    scenario: str = "C",
    time_limit_seconds: float = 6.0,
    ga_runs: int = 10,
    include_cpp: bool = True,
    include_scenarios_abc: bool = False,
    llm_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run all required methods on the same instance with the same validator and build the leaderboard."""
    inst = normalize_instance(instance)
    results: List[Dict[str, Any]] = []

    def _summarize(label: str, res: Dict[str, Any]) -> Dict[str, Any]:
        v = res["validation"]
        m = v["metrics"]
        row: Dict[str, Any] = {
            "label": label,
            "method": res["method"],
            "scenario": res.get("scenario", scenario.upper()),
            "status": res.get("status", ""),
            "feasible": v["feasible"],
            "hard_violations": v["hard_violations_total"],
            "hard_by_type": v["hard_violations_by_type"],
            "soft_penalty": v["soft_penalty_total"],
            "student_idle_hours": m["student_idle_hours"],
            "teacher_idle_hours": m["teacher_idle_hours"],
            "room_type_mismatches": m["room_type_mismatches"],
            "preferences_satisfied_pct": m["preferences_satisfied_pct"],
            "elapsed_seconds": res["elapsed_seconds"],
        }
        if "multirun_stats" in res:
            row["multirun_stats"] = res["multirun_stats"]
        if "rounds" in res:
            row["rounds"] = res["rounds"]
        return row

    # 1. CP-SAT (R2)
    scenarios_to_run = ["A", "B", "C"] if include_scenarios_abc else [scenario.upper()]
    best_cpsat_assignments = None
    for sc in scenarios_to_run:
        res_cp = solve_cpsat(inst, scenario=sc, time_limit_seconds=time_limit_seconds)
        results.append(_summarize(f"CP-SAT (Escenario {sc})", res_cp))
        if sc == scenario.upper() or best_cpsat_assignments is None:
            best_cpsat_assignments = res_cp["assignments"]

    # 2. Genetic Algorithm (R3 - multi-run)
    ga_per_run = max(0.6, min(2.0, time_limit_seconds / max(1, min(ga_runs, 4))))
    res_ga = solve_ga_multirun(
        inst,
        scenario=scenario,
        runs=ga_runs,
        time_limit_per_run=ga_per_run,
    )
    results.append(_summarize(f"Algoritmo Genético ({ga_runs} corridas)", res_ga))

    # 3. Local Search - Hill Climbing with restarts (R4)
    res_hc = solve_hill_climbing(inst, scenario=scenario, time_limit_seconds=time_limit_seconds)
    results.append(_summarize("Búsqueda Local (Hill Climbing)", res_hc))

    # 4. Backtracking with MRV heuristic (R4)
    res_mrv = solve_backtracking_mrv(inst, scenario=scenario, time_limit_seconds=time_limit_seconds)
    results.append(_summarize("Backtracking Heurístico (MRV)", res_mrv))

    # 5. Legacy C++ Backtracking solver (user's existing solver)
    if include_cpp and inst["metadata"].get("program") == "ITIID":
        res_cpp = solve_cpp_legacy(inst, scenario=scenario, time_limit_seconds=time_limit_seconds)
        if res_cpp["status"] != "SOLVER_EXE_NOT_FOUND":
            results.append(_summarize("Backtracking C++ (Original)", res_cpp))

    # 6. Direct LLM without & with validator feedback (R6 / P1)
    res_llm0 = solve_llm_direct(inst, scenario=scenario, with_validator_feedback=False, llm_config=llm_config)
    results.append(_summarize("LLM Directo (sin validador)", res_llm0))

    res_llm1 = solve_llm_direct(inst, scenario=scenario, with_validator_feedback=True, feedback_rounds=2, llm_config=llm_config)
    results.append(_summarize("LLM Directo (+ corrección validador)", res_llm1))

    # Official leaderboard ordering: feasible first, then hard_violations, soft_penalty, elapsed_seconds
    leaderboard = sorted(
        results,
        key=lambda r: (0 if r["feasible"] else 1, r["hard_violations"], r["soft_penalty"], r["elapsed_seconds"]),
    )
    for rank, row in enumerate(leaderboard, start=1):
        row["rank"] = rank

    # Optional I4 stability check if instance carries a change_request
    i4_reschedule = None
    if inst["metadata"].get("change_request") and best_cpsat_assignments:
        i4_reschedule = apply_change_and_reschedule(
            inst,
            baseline_assignments=best_cpsat_assignments,
            request_text=inst["metadata"]["change_request"],
            scenario=scenario,
            time_limit_seconds=time_limit_seconds,
            llm_config=llm_config,
        )

    return {
        "instance_id": inst["metadata"]["instance_id"],
        "scenario": scenario.upper(),
        "time_limit_seconds": time_limit_seconds,
        "summary": {
            "courses": len(inst["courses"]),
            "total_sessions": sum(c["weekly_sessions"] for c in inst["courses"]),
            "teachers": len(inst["teachers"]),
            "groups": len(inst["groups"]),
            "rooms": len(inst["rooms"]),
        },
        "leaderboard": leaderboard,
        "best_schedule": best_cpsat_assignments or [],
        "i4_reschedule": {
            "summary": i4_reschedule["summary"],
            "stability": i4_reschedule["reschedule_result"]["validation"].get("stability"),
            "patch": i4_reschedule["patch"],
        } if i4_reschedule and i4_reschedule.get("ok") else None,
    }
