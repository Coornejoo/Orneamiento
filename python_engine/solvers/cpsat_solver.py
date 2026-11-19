"""R2: OR-Tools CP-SAT solver with Scenarios A/B/C and I4 minimal-perturbation rescheduling."""

from __future__ import annotations

import math
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from ..schema import SCENARIO_WEIGHTS, normalize_instance, valid_hours, valid_slots
from ..validator import validate_schedule


def _add_idle_gap_penalties(
    model: cp_model.CpModel,
    occ_vars: Dict[Tuple[int, int, int], cp_model.IntVar],
    entity_ids: List[int],
    num_days: int,
    v_hours: List[int],
    weight: int,
    prefix: str,
    objective_terms: List[Any],
) -> None:
    """Exact linear encoding of idle gaps between first and last class of each day."""
    if weight <= 0 or len(v_hours) < 3:
        return
    for eid in entity_ids:
        for d in range(num_days):
            day_occ = [occ_vars.get((eid, d, h)) for h in v_hours]
            if not any(v is not None for v in day_occ):
                continue
            # Build prefix_has[i] = OR(occ[0..i]) and suffix_has[i] = OR(occ[i..n-1])
            n = len(v_hours)
            pre: List[cp_model.IntVar] = []
            for i in range(n):
                p = model.NewBoolVar(f"{prefix}_pre_{eid}_{d}_{i}")
                cur = day_occ[i]
                if i == 0:
                    if cur is not None:
                        model.Add(p == cur)
                    else:
                        model.Add(p == 0)
                else:
                    if cur is not None:
                        model.AddMaxEquality(p, [pre[i - 1], cur])
                    else:
                        model.Add(p == pre[i - 1])
                pre.append(p)

            suf: List[Optional[cp_model.IntVar]] = [None] * n
            for i in range(n - 1, -1, -1):
                s = model.NewBoolVar(f"{prefix}_suf_{eid}_{d}_{i}")
                cur = day_occ[i]
                if i == n - 1:
                    if cur is not None:
                        model.Add(s == cur)
                    else:
                        model.Add(s == 0)
                else:
                    if cur is not None:
                        model.AddMaxEquality(s, [suf[i + 1], cur])
                    else:
                        model.Add(s == suf[i + 1])
                suf[i] = s

            # Gap at index i (1..n-2): pre[i-1] == 1 AND suf[i+1] == 1 AND occ[i] == 0
            for i in range(1, n - 1):
                gap = model.NewBoolVar(f"{prefix}_gap_{eid}_{d}_{i}")
                cur = day_occ[i]
                if cur is not None:
                    model.Add(gap >= pre[i - 1] + suf[i + 1] - cur - 1)
                else:
                    model.Add(gap >= pre[i - 1] + suf[i + 1] - 1)
                objective_terms.append(gap * weight)


def solve_cpsat(
    instance: Dict[str, Any],
    scenario: str = "C",
    time_limit_seconds: float = 15.0,
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
    reschedule_move_weight: int = 500,
) -> Dict[str, Any]:
    """Solve timetabling instance with OR-Tools CP-SAT.

    - Hard constraints: exact sessions, teacher/group/room no-overlap, availability,
      shared busy slots, room capacity, hard approved preferences.
    - Soft objective: weighted by scenario A (students), B (teachers), or C (balanced).
    - Rescheduling (I4): if baseline_assignments is provided, heavily penalizes moving
      any session from its original slot (and mildly from its room).
    """
    t0 = time.perf_counter()
    inst = normalize_instance(instance)
    meta = inst["metadata"]
    num_days = len(meta["days"])
    slots_per_day = len(meta["time_slots"])
    v_hours = valid_hours(meta)
    v_slots = valid_slots(meta)
    weights = SCENARIO_WEIGHTS.get(scenario.upper(), SCENARIO_WEIGHTS["C"])

    teachers = {t["id"]: t for t in inst["teachers"]}
    rooms = {r["id"]: r for r in inst["rooms"]}
    groups = {g["id"]: g for g in inst["groups"]}
    courses = inst["courses"]

    # Precompute blocked slots for teachers and rooms
    teacher_blocked: Dict[int, set[int]] = {
        tid: set(t["unavailable_slots"]) | set(t["shared_busy_slots"])
        for tid, t in teachers.items()
    }
    room_blocked: Dict[int, set[int]] = {
        rid: set(r["unavailable_slots"]) | set(r["shared_busy_slots"])
        for rid, r in rooms.items()
    }

    # Incorporate hard approved preferences that forbid slots directly into teacher_blocked
    approved_prefs = [p for p in inst["preferences"] if p.get("approved", True)]
    hard_prefs_other = []
    for p in approved_prefs:
        if not p.get("hard", False):
            continue
        tid = p.get("teacher_id")
        ptype = p.get("type")
        if tid in teacher_blocked and ptype == "avoid_day" and p.get("day") is not None:
            d = int(p["day"])
            for h in range(slots_per_day):
                teacher_blocked[tid].add(d * slots_per_day + h)
        elif tid in teacher_blocked and ptype == "avoid_time_range" and p.get("hour_start") is not None and p.get("hour_end") is not None:
            hs, he = int(p["hour_start"]), int(p["hour_end"])
            days_iter = [int(p["day"])] if p.get("day") is not None else range(num_days)
            for d in days_iter:
                for h in range(hs, he + 1):
                    teacher_blocked[tid].add(d * slots_per_day + h)
        elif tid in teacher_blocked and ptype == "avoid_early":
            lim = int(p["hour_end"]) if p.get("hour_end") is not None else 1
            for d in range(num_days):
                for h in range(0, lim + 1):
                    teacher_blocked[tid].add(d * slots_per_day + h)
        elif tid in teacher_blocked and ptype == "avoid_late":
            lim = int(p["hour_start"]) if p.get("hour_start") is not None else 14
            for d in range(num_days):
                for h in range(lim, slots_per_day):
                    teacher_blocked[tid].add(d * slots_per_day + h)
        else:
            hard_prefs_other.append(p)

    model = cp_model.CpModel()
    y: Dict[Tuple[int, int], cp_model.IntVar] = {}
    x: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
    objective_terms: List[Any] = []

    courses_by_teacher: Dict[int, List[int]] = defaultdict(list)
    courses_by_group: Dict[int, List[int]] = defaultdict(list)
    course_by_id = {c["id"]: c for c in courses}
    room_slot_vars: Dict[Tuple[int, int], List[cp_model.IntVar]] = defaultdict(list)

    for c in courses:
        cid = c["id"]
        tid = c["teacher_id"]
        gid = c["group_id"]
        courses_by_teacher[tid].append(cid)
        courses_by_group[gid].append(cid)

        t_block = teacher_blocked.get(tid, set())
        compat_rooms = [r for r in inst["rooms"] if r["capacity"] >= c["students"]]
        req_type = c.get("required_room_type", "any")

        c_slot_vars = []
        for s in v_slots:
            if s in t_block:
                continue
            avail_rooms = [r for r in compat_rooms if s not in room_blocked[r["id"]]]
            if not avail_rooms:
                continue
            yv = model.NewBoolVar(f"y_{cid}_{s}")
            y[(cid, s)] = yv
            c_slot_vars.append(yv)

            r_vars = []
            for r in avail_rooms:
                rid = r["id"]
                xv = model.NewBoolVar(f"x_{cid}_{s}_{rid}")
                x[(cid, s, rid)] = xv
                r_vars.append(xv)
                room_slot_vars[(rid, s)].append(xv)
                # Soft penalty: room type mismatch
                if req_type in ("aula", "laboratorio") and r["room_type"] != req_type:
                    objective_terms.append(xv * weights["room_type_mismatch"])

            model.Add(sum(r_vars) == yv)

        # Hard: exact weekly sessions
        model.Add(sum(c_slot_vars) == c["weekly_sessions"])

        # Soft: course spread across week (penalize > ideal sessions per day)
        ideal_per_day = max(1, math.ceil(c["weekly_sessions"] / max(1, num_days)))
        for d in range(num_days):
            day_ys = [y[(cid, d * slots_per_day + h)] for h in v_hours if (cid, d * slots_per_day + h) in y]
            if len(day_ys) > ideal_per_day:
                excess = model.NewIntVar(0, len(day_ys), f"cspread_{cid}_{d}")
                model.Add(excess >= sum(day_ys) - ideal_per_day)
                objective_terms.append(excess * weights["course_spread"])

    # Hard: no teacher conflict + build teacher occupancy indicators
    teacher_occ: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
    for tid, cids in courses_by_teacher.items():
        for d in range(num_days):
            day_occ_list = []
            for h in v_hours:
                s = d * slots_per_day + h
                vars_here = [y[(cid, s)] for cid in cids if (cid, s) in y]
                if not vars_here:
                    continue
                if len(vars_here) > 1:
                    model.Add(sum(vars_here) <= 1)
                occ = model.NewBoolVar(f"tocc_{tid}_{d}_{h}")
                model.Add(occ == sum(vars_here))
                teacher_occ[(tid, d, h)] = occ
                day_occ_list.append(occ)

    # Hard: no group conflict + build group occupancy indicators + soft student long days
    group_occ: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
    for gid, cids in courses_by_group.items():
        max_dh = groups.get(gid, {}).get("max_daily_hours", 7)
        for d in range(num_days):
            day_occ_list = []
            for h in v_hours:
                s = d * slots_per_day + h
                vars_here = [y[(cid, s)] for cid in cids if (cid, s) in y]
                if not vars_here:
                    continue
                if len(vars_here) > 1:
                    model.Add(sum(vars_here) <= 1)
                occ = model.NewBoolVar(f"gocc_{gid}_{d}_{h}")
                model.Add(occ == sum(vars_here))
                group_occ[(gid, d, h)] = occ
                day_occ_list.append(occ)
            if len(day_occ_list) > max_dh and weights["student_long_day"] > 0:
                exc = model.NewIntVar(0, len(day_occ_list), f"g_long_{gid}_{d}")
                model.Add(exc >= sum(day_occ_list) - max_dh)
                objective_terms.append(exc * weights["student_long_day"])

    # Hard: no room conflict
    for (rid, s), xvars in room_slot_vars.items():
        if len(xvars) > 1:
            model.Add(sum(xvars) <= 1)

    # Soft: exact student & teacher idle gap penalties
    _add_idle_gap_penalties(
        model, group_occ, list(courses_by_group.keys()), num_days, v_hours,
        weights["student_idle"], "g", objective_terms,
    )
    _add_idle_gap_penalties(
        model, teacher_occ, list(courses_by_teacher.keys()), num_days, v_hours,
        weights["teacher_idle"], "t", objective_terms,
    )

    # Soft: teacher daily load balance (penalize daily load exceeding avg + 1)
    if weights["teacher_load_balance"] > 0:
        for tid, cids in courses_by_teacher.items():
            total_hrs = sum(course_by_id[cid]["weekly_sessions"] for cid in cids)
            target_cap = max(2, math.ceil(total_hrs / max(1, num_days)) + 1)
            for d in range(num_days):
                d_vars = [teacher_occ[(tid, d, h)] for h in v_hours if (tid, d, h) in teacher_occ]
                if len(d_vars) > target_cap:
                    exc = model.NewIntVar(0, len(d_vars), f"tbal_{tid}_{d}")
                    model.Add(exc >= sum(d_vars) - target_cap)
                    objective_terms.append(exc * weights["teacher_load_balance"])

    # Remaining hard preferences (e.g., max_daily_hours) & soft preferences
    for pref in approved_prefs:
        tid = pref.get("teacher_id")
        if tid not in courses_by_teacher:
            continue
        is_hard = bool(pref.get("hard", False))
        if is_hard and pref not in hard_prefs_other:
            continue  # already handled in teacher_blocked
        ptype = pref.get("type")
        pw = max(1, int(pref.get("weight", 10)) // 5) * weights["preference_violation"]

        if ptype == "avoid_day" and pref.get("day") is not None:
            d = int(pref["day"])
            for h in v_hours:
                if (tid, d, h) in teacher_occ:
                    objective_terms.append(teacher_occ[(tid, d, h)] * pw)

        elif ptype == "prefer_day" and pref.get("day") is not None:
            d = int(pref["day"])
            d_vars = [teacher_occ[(tid, d, h)] for h in v_hours if (tid, d, h) in teacher_occ]
            if d_vars:
                missing_day = model.NewBoolVar(f"prefday_{pref['id']}")
                model.Add(sum(d_vars) + missing_day >= 1)
                objective_terms.append(missing_day * pw)

        elif ptype == "avoid_time_range" and pref.get("hour_start") is not None and pref.get("hour_end") is not None:
            hs, he = int(pref["hour_start"]), int(pref["hour_end"])
            days_iter = [int(pref["day"])] if pref.get("day") is not None else range(num_days)
            for d in days_iter:
                for h in v_hours:
                    if hs <= h <= he and (tid, d, h) in teacher_occ:
                        objective_terms.append(teacher_occ[(tid, d, h)] * pw)

        elif ptype == "prefer_time_range" and pref.get("hour_start") is not None and pref.get("hour_end") is not None:
            hs, he = int(pref["hour_start"]), int(pref["hour_end"])
            days_iter = [int(pref["day"])] if pref.get("day") is not None else range(num_days)
            for d in days_iter:
                for h in v_hours:
                    if not (hs <= h <= he) and (tid, d, h) in teacher_occ:
                        objective_terms.append(teacher_occ[(tid, d, h)] * pw)

        elif ptype == "avoid_early":
            lim = int(pref["hour_end"]) if pref.get("hour_end") is not None else 1
            for d in range(num_days):
                for h in v_hours:
                    if h <= lim and (tid, d, h) in teacher_occ:
                        objective_terms.append(teacher_occ[(tid, d, h)] * pw)

        elif ptype == "avoid_late":
            lim = int(pref["hour_start"]) if pref.get("hour_start") is not None else 14
            for d in range(num_days):
                for h in v_hours:
                    if h >= lim and (tid, d, h) in teacher_occ:
                        objective_terms.append(teacher_occ[(tid, d, h)] * pw)

        elif ptype == "max_daily_hours" and pref.get("value") is not None:
            lim = int(pref["value"])
            for d in range(num_days):
                d_vars = [teacher_occ[(tid, d, h)] for h in v_hours if (tid, d, h) in teacher_occ]
                if len(d_vars) > lim:
                    if is_hard:
                        model.Add(sum(d_vars) <= lim)
                    else:
                        exc = model.NewIntVar(0, len(d_vars), f"pmaxd_{pref['id']}_{d}")
                        model.Add(exc >= sum(d_vars) - lim)
                        objective_terms.append(exc * pw)

    # I4 Rescheduling: preserve baseline slots & rooms as much as possible
    if baseline_assignments:
        base_slot_counts: Dict[Tuple[int, int], int] = Counter()
        base_exact_counts: Dict[Tuple[int, int, int], int] = Counter()
        for a in baseline_assignments:
            cid = int(a["course_id"])
            s = int(a.get("slot", a.get("start_slot", -1)))
            rid = int(a["room_id"])
            base_slot_counts[(cid, s)] += 1
            base_exact_counts[(cid, s, rid)] += 1

        # Reward keeping each baseline (cid, s) -> equivalent to penalizing moving it
        for (cid, s), cnt in base_slot_counts.items():
            if (cid, s) in y:
                # 1 - y[(cid, s)] is 1 if this baseline session moved
                objective_terms.append((1 - y[(cid, s)]) * reschedule_move_weight)
        for (cid, s, rid), cnt in base_exact_counts.items():
            if (cid, s, rid) in x:
                objective_terms.append((1 - x[(cid, s, rid)]) * 20)

    if objective_terms:
        model.Minimize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_seconds)
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    elapsed = round(time.perf_counter() - t0, 4)

    status_name = solver.StatusName(status)
    assignments: List[Dict[str, Any]] = []

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for (cid, s, rid), xv in x.items():
            if solver.Value(xv) == 1:
                c = course_by_id[cid]
                assignments.append({
                    "course_id": cid,
                    "group_id": c["group_id"],
                    "teacher_id": c["teacher_id"],
                    "room_id": rid,
                    "slot": s,
                    "start_slot": s,  # backwards compatibility with legacy React
                })
        assignments.sort(key=lambda a: (a["slot"], a["group_id"], a["course_id"]))

    validation = validate_schedule(inst, assignments, scenario=scenario, baseline_assignments=baseline_assignments)

    return {
        "method": "cpsat",
        "scenario": scenario.upper(),
        "status": status_name,
        "elapsed_seconds": elapsed,
        "assignments": assignments,
        "validation": validation,
    }
