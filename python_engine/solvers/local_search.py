"""R4: Local Search (Hill Climbing with restarts + repair) & Backtracking with MRV heuristic."""

from __future__ import annotations

import random
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from ..validator import validate_schedule
from ._helpers import FastContext


def _score(hard: int, soft: int) -> int:
    return hard * 100_000 + soft


def solve_hill_climbing(
    instance: Dict[str, Any],
    scenario: str = "C",
    time_limit_seconds: float = 10.0,
    max_restarts: int = 12,
    seed: int = 42,
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Hill Climbing with random restarts, relocate/swap neighborhoods, and repair."""
    t0 = time.perf_counter()
    deadline = t0 + max(0.5, float(time_limit_seconds))
    rng = random.Random(seed)
    ctx = FastContext(instance, scenario=scenario)

    if not ctx.sessions:
        val = validate_schedule(ctx.inst, [], scenario=scenario, baseline_assignments=baseline_assignments)
        return {"method": "hill_climbing", "scenario": scenario.upper(), "elapsed_seconds": 0.0, "restarts": 0, "assignments": [], "validation": val}

    best_chrom: Optional[List[Tuple[int, int]]] = None
    best_hard, best_soft = 10**9, 10**9
    restarts_done = 0
    n_sess = len(ctx.sessions)

    for restart in range(max_restarts):
        if time.perf_counter() >= deadline:
            break
        restarts_done += 1
        cur = ctx.constructive_schedule(rng)
        cur = ctx.repair(cur, rng, max_passes=4)
        cur_h, cur_s = ctx.evaluate(cur)
        cur_sc = _score(cur_h, cur_s)

        if cur_sc < _score(best_hard, best_soft):
            best_chrom = list(cur)
            best_hard, best_soft = cur_h, cur_s

        # Steepest / first-improvement sampled hill climbing
        no_improve = 0
        max_no_improve = min(220, max(60, n_sess * 3))
        while time.perf_counter() < deadline and no_improve < max_no_improve:
            move_type = rng.random()
            cand = list(cur)

            if move_type < 0.65:
                # Neighborhood 1: Relocate one session to a random valid (slot, room)
                idx = rng.randrange(n_sess)
                cid = ctx.sessions[idx][0]
                s = rng.choice(ctx.course_legal_slots[cid])
                rid = rng.choice(ctx.course_compat_rooms[cid])
                cand[idx] = (s, rid)
            elif move_type < 0.88 and n_sess >= 2:
                # Neighborhood 2: Swap slots between two sessions
                i, j = rng.sample(range(n_sess), 2)
                ci, cj = ctx.sessions[i][0], ctx.sessions[j][0]
                si, ri = cand[i]
                sj, rj = cand[j]
                if sj in ctx.course_legal_slots[ci] and si in ctx.course_legal_slots[cj]:
                    cand[i] = (sj, ri)
                    cand[j] = (si, rj)
                else:
                    no_improve += 1
                    continue
            else:
                # Neighborhood 3: Switch room of a session to preferred room type
                idx = rng.randrange(n_sess)
                cid = ctx.sessions[idx][0]
                s, _ = cand[idx]
                rid = rng.choice(ctx.course_pref_rooms[cid])
                cand[idx] = (s, rid)

            ch, cs = ctx.evaluate(cand)
            csc = _score(ch, cs)
            if csc < cur_sc:
                cur, cur_h, cur_s, cur_sc = cand, ch, cs, csc
                no_improve = 0
                if cur_sc < _score(best_hard, best_soft):
                    best_chrom = list(cur)
                    best_hard, best_soft = cur_h, cur_s
            else:
                no_improve += 1

    elapsed = round(time.perf_counter() - t0, 4)
    assignments = ctx.chromosome_to_assignments(best_chrom) if best_chrom is not None else []
    validation = validate_schedule(ctx.inst, assignments, scenario=scenario, baseline_assignments=baseline_assignments)

    return {
        "method": "hill_climbing",
        "scenario": scenario.upper(),
        "status": "FEASIBLE" if validation["feasible"] else "INFEASIBLE_BEST_EFFORT",
        "elapsed_seconds": elapsed,
        "restarts": restarts_done,
        "assignments": assignments,
        "validation": validation,
    }


def solve_backtracking_mrv(
    instance: Dict[str, Any],
    scenario: str = "C",
    time_limit_seconds: float = 10.0,
    seed: int = 42,
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Backtracking with Minimum Remaining Values (MRV / menor dominio) + forward check + repair fallback."""
    t0 = time.perf_counter()
    deadline = t0 + max(0.5, float(time_limit_seconds))
    rng = random.Random(seed)
    ctx = FastContext(instance, scenario=scenario)

    n = len(ctx.sessions)
    if n == 0:
        val = validate_schedule(ctx.inst, [], scenario=scenario, baseline_assignments=baseline_assignments)
        return {"method": "backtracking_mrv", "scenario": scenario.upper(), "elapsed_seconds": 0.0, "nodes_visited": 0, "assignments": [], "validation": val}

    assigned: List[Optional[Tuple[int, int]]] = [None] * n
    t_busy: set[Tuple[int, int]] = set()
    g_busy: set[Tuple[int, int]] = set()
    r_busy: set[Tuple[int, int]] = set()
    c_day_cnt: Counter = Counter()

    nodes = 0
    best_partial: List[Optional[Tuple[int, int]]] = [None] * n
    best_depth = 0
    timed_out = False

    def legal_candidates(idx: int) -> List[Tuple[int, int]]:
        cid = ctx.sessions[idx][0]
        c = ctx.courses[cid]
        tid, gid = c["teacher_id"], c["group_id"]
        ideal = ctx.ideal_per_day[cid]
        cands = []
        for s in ctx.course_legal_slots[cid]:
            if (tid, s) in t_busy or (gid, s) in g_busy:
                continue
            # Pick first available room (preferred type first)
            for rid in ctx.course_compat_rooms[cid]:
                if s not in ctx.room_blocked[rid] and (rid, s) not in r_busy:
                    cands.append((s, rid))
                    break
        # Order candidates: respect weekly spread and cluster group classes to reduce idle gaps
        cands.sort(key=lambda pair: (c_day_cnt[(cid, pair[0] // ctx.slots_per_day)] >= ideal, pair[0] % ctx.slots_per_day, pair[0] // ctx.slots_per_day))
        return cands

    unassigned = set(range(n))

    def backtrack(depth: int) -> bool:
        nonlocal nodes, best_depth, best_partial, timed_out
        if depth > best_depth:
            best_depth = depth
            best_partial = list(assigned)
        if not unassigned:
            return True
        if time.perf_counter() >= deadline:
            timed_out = True
            return False

        # MRV heuristic: select unassigned session with smallest legal domain
        best_idx = -1
        best_dom: Optional[List[Tuple[int, int]]] = None
        for idx in unassigned:
            dom = legal_candidates(idx)
            if not dom:
                return False  # Forward check fail-fast
            if best_dom is None or len(dom) < len(best_dom):
                best_dom = dom
                best_idx = idx
                if len(best_dom) == 1:
                    break

        assert best_dom is not None
        cid = ctx.sessions[best_idx][0]
        c = ctx.courses[cid]
        tid, gid = c["teacher_id"], c["group_id"]

        unassigned.remove(best_idx)
        # Try up to 14 top candidates to avoid deep thrashing on huge instances
        for s, rid in best_dom[:14]:
            nodes += 1
            assigned[best_idx] = (s, rid)
            t_busy.add((tid, s))
            g_busy.add((gid, s))
            r_busy.add((rid, s))
            c_day_cnt[(cid, s // ctx.slots_per_day)] += 1

            if backtrack(depth + 1):
                return True

            assigned[best_idx] = None
            t_busy.remove((tid, s))
            g_busy.remove((gid, s))
            r_busy.remove((rid, s))
            c_day_cnt[(cid, s // ctx.slots_per_day)] -= 1
            if timed_out:
                break

        unassigned.add(best_idx)
        return False

    solved = backtrack(0)

    if solved:
        final_chrom = [x for x in assigned if x is not None]
    else:
        # Fill remaining slots greedily + repair
        final_chrom = []
        for idx, val in enumerate(best_partial):
            if val is not None:
                final_chrom.append(val)
            else:
                cid = ctx.sessions[idx][0]
                final_chrom.append((rng.choice(ctx.course_legal_slots[cid]), rng.choice(ctx.course_compat_rooms[cid])))
        final_chrom = ctx.repair(final_chrom, rng, max_passes=5)

    elapsed = round(time.perf_counter() - t0, 4)
    assignments = ctx.chromosome_to_assignments(final_chrom)
    validation = validate_schedule(ctx.inst, assignments, scenario=scenario, baseline_assignments=baseline_assignments)

    return {
        "method": "backtracking_mrv",
        "scenario": scenario.upper(),
        "status": "FEASIBLE" if validation["feasible"] else ("TIMEOUT_REPAIRED" if timed_out else "INFEASIBLE"),
        "elapsed_seconds": elapsed,
        "nodes_visited": nodes,
        "assignments": assignments,
        "validation": validation,
    }
