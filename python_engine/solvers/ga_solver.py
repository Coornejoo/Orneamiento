"""R3: Genetic Algorithm solver with tournament selection, course-block crossover, mutation, repair, and 10-run stats."""

from __future__ import annotations

import random
import statistics
import time
from typing import Any, Dict, List, Optional, Tuple

from ..validator import validate_schedule
from ._helpers import FastContext


def _score(hard: int, soft: int) -> int:
    return hard * 100_000 + soft


def solve_ga(
    instance: Dict[str, Any],
    scenario: str = "C",
    time_limit_seconds: float = 8.0,
    population_size: int = 36,
    generations: int = 80,
    crossover_rate: float = 0.85,
    mutation_rate: float = 0.15,
    elitism: int = 2,
    seed: int = 42,
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Single run of the Genetic Algorithm for ITIID timetabling."""
    t0 = time.perf_counter()
    deadline = t0 + max(0.5, float(time_limit_seconds))
    rng = random.Random(seed)
    ctx = FastContext(instance, scenario=scenario)
    n_sess = len(ctx.sessions)

    if n_sess == 0:
        val = validate_schedule(ctx.inst, [], scenario=scenario, baseline_assignments=baseline_assignments)
        return {
            "method": "genetic_algorithm",
            "scenario": scenario.upper(),
            "status": "FEASIBLE",
            "elapsed_seconds": 0.0,
            "generations_run": 0,
            "assignments": [],
            "validation": val,
        }

    # Pre-group session indices by course for course-block crossover
    course_indices: Dict[int, List[int]] = {}
    for idx, (cid, _) in enumerate(ctx.sessions):
        course_indices.setdefault(cid, []).append(idx)
    course_ids = list(course_indices.keys())

    # Initialize population with repaired constructive solutions
    pop: List[List[Tuple[int, int]]] = []
    pop_scores: List[Tuple[int, int, int]] = []  # (score, hard, soft)
    for _ in range(population_size):
        if time.perf_counter() >= deadline and pop:
            break
        ind = ctx.constructive_schedule(rng)
        ind = ctx.repair(ind, rng, max_passes=2)
        h, s = ctx.evaluate(ind)
        pop.append(ind)
        pop_scores.append((_score(h, s), h, s))

    def tournament() -> List[Tuple[int, int]]:
        k = min(3, len(pop))
        picks = rng.sample(range(len(pop)), k)
        best_i = min(picks, key=lambda i: pop_scores[i][0])
        return pop[best_i]

    def crossover(p1: List[Tuple[int, int]], p2: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
        if rng.random() > crossover_rate:
            return list(p1)
        child = list(p1)
        for cid in course_ids:
            if rng.random() < 0.5:
                for idx in course_indices[cid]:
                    child[idx] = p2[idx]
        return child

    def mutate(ind: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
        if rng.random() > mutation_rate:
            return ind
        # Mutate 1 to 3 genes
        num_mut = rng.randint(1, min(3, n_sess))
        for _ in range(num_mut):
            if rng.random() < 0.7 or n_sess < 2:
                idx = rng.randrange(n_sess)
                cid = ctx.sessions[idx][0]
                s = rng.choice(ctx.course_legal_slots[cid])
                rid = rng.choice(ctx.course_compat_rooms[cid])
                ind[idx] = (s, rid)
            else:
                i, j = rng.sample(range(n_sess), 2)
                ci, cj = ctx.sessions[i][0], ctx.sessions[j][0]
                si, ri = ind[i]
                sj, rj = ind[j]
                if sj in ctx.course_legal_slots[ci] and si in ctx.course_legal_slots[cj]:
                    ind[i] = (sj, ri)
                    ind[j] = (si, rj)
        return ind

    best_idx = min(range(len(pop)), key=lambda i: pop_scores[i][0])
    best_ind = list(pop[best_idx])
    best_sc, best_h, best_s = pop_scores[best_idx]
    history = [{"generation": 0, "hard": best_h, "soft": best_s}]

    gens_run = 0
    for gen in range(1, generations + 1):
        if time.perf_counter() >= deadline:
            break
        gens_run = gen

        # Sort indices for elitism
        ranked = sorted(range(len(pop)), key=lambda i: pop_scores[i][0])
        new_pop: List[List[Tuple[int, int]]] = [list(pop[i]) for i in ranked[:elitism]]
        new_scores: List[Tuple[int, int, int]] = [pop_scores[i] for i in ranked[:elitism]]

        while len(new_pop) < len(pop):
            if time.perf_counter() >= deadline:
                break
            p1 = tournament()
            p2 = tournament()
            child = crossover(p1, p2)
            child = mutate(child)
            h, s = ctx.evaluate(child)
            if h > 0:
                child = ctx.repair(child, rng, max_passes=2)
                h, s = ctx.evaluate(child)
            sc = _score(h, s)
            new_pop.append(child)
            new_scores.append((sc, h, s))
            if sc < best_sc:
                best_ind = list(child)
                best_sc, best_h, best_s = sc, h, s

        pop = new_pop
        pop_scores = new_scores
        if gen % 10 == 0 or gen == generations:
            history.append({"generation": gen, "hard": best_h, "soft": best_s})

    # Final repair polish if still infeasible
    if best_h > 0:
        best_ind = ctx.repair(best_ind, rng, max_passes=5)

    elapsed = round(time.perf_counter() - t0, 4)
    assignments = ctx.chromosome_to_assignments(best_ind)
    validation = validate_schedule(ctx.inst, assignments, scenario=scenario, baseline_assignments=baseline_assignments)

    return {
        "method": "genetic_algorithm",
        "scenario": scenario.upper(),
        "status": "FEASIBLE" if validation["feasible"] else "INFEASIBLE_BEST_EFFORT",
        "elapsed_seconds": elapsed,
        "generations_run": gens_run,
        "seed": seed,
        "convergence": history,
        "assignments": assignments,
        "validation": validation,
    }


def solve_ga_multirun(
    instance: Dict[str, Any],
    scenario: str = "C",
    runs: int = 10,
    time_limit_per_run: float = 3.0,
    population_size: int = 30,
    generations: int = 60,
    base_seed: int = 100,
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run GA `runs` times (default 10 per R3 spec) and aggregate statistics + best schedule."""
    t0 = time.perf_counter()
    run_summaries: List[Dict[str, Any]] = []
    best_result: Optional[Dict[str, Any]] = None
    best_key = (10**9, 10**9)

    for r in range(runs):
        res = solve_ga(
            instance,
            scenario=scenario,
            time_limit_seconds=time_limit_per_run,
            population_size=population_size,
            generations=generations,
            seed=base_seed + r,
            baseline_assignments=baseline_assignments,
        )
        v = res["validation"]
        key = (v["hard_violations_total"], v["soft_penalty_total"])
        run_summaries.append({
            "run": r + 1,
            "seed": base_seed + r,
            "feasible": v["feasible"],
            "hard_violations": v["hard_violations_total"],
            "soft_penalty": v["soft_penalty_total"],
            "student_idle_hours": v["metrics"]["student_idle_hours"],
            "teacher_idle_hours": v["metrics"]["teacher_idle_hours"],
            "elapsed_seconds": res["elapsed_seconds"],
        })
        if key < best_key:
            best_key = key
            best_result = res

    assert best_result is not None
    soft_vals = [x["soft_penalty"] for x in run_summaries]
    hard_vals = [x["hard_violations"] for x in run_summaries]
    time_vals = [x["elapsed_seconds"] for x in run_summaries]
    feasible_cnt = sum(1 for x in run_summaries if x["feasible"])

    best_result["multirun_stats"] = {
        "runs": runs,
        "feasible_runs": feasible_cnt,
        "feasible_rate_pct": round(100.0 * feasible_cnt / max(1, runs), 2),
        "best_hard": min(hard_vals),
        "avg_hard": round(statistics.mean(hard_vals), 2),
        "best_soft": min(soft_vals),
        "avg_soft": round(statistics.mean(soft_vals), 2),
        "std_soft": round(statistics.stdev(soft_vals), 2) if len(soft_vals) > 1 else 0.0,
        "avg_time_seconds": round(statistics.mean(time_vals), 4),
        "total_time_seconds": round(time.perf_counter() - t0, 4),
        "runs_detail": run_summaries,
    }
    return best_result
