"""Official common validator (arbitro unico) for ITIID timetabling schedules.

Evaluates ANY schedule (CP-SAT, GA, Local Search, C++, Direct LLM, Manual)
with identical hard-constraint checks, soft-penalty scoring, quality metrics,
and I4 stability measurement.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from .schema import SCENARIO_WEIGHTS, normalize_instance, slot_to_day_hour


def _compute_daily_gaps(hours_sorted: List[int], break_hours: set[int]) -> int:
    """Count idle teaching slots between first and last class of a day (excluding breaks)."""
    if len(hours_sorted) <= 1:
        return 0
    occupied = set(hours_sorted)
    gaps = 0
    for h in range(hours_sorted[0] + 1, hours_sorted[-1]):
        if h not in occupied and h not in break_hours:
            gaps += 1
    return gaps


def _check_preference(
    pref: Dict[str, Any],
    teacher_slots: Dict[int, List[Tuple[int, int]]],
    group_slots: Dict[int, List[Tuple[int, int]]],
    break_hours: set[int],
) -> Tuple[bool, int, str]:
    """Return (satisfied, violation_count, detail)."""
    ptype = pref.get("type", "")
    tid = pref.get("teacher_id")
    gid = pref.get("group_id")
    day = pref.get("day")
    h_start = pref.get("hour_start")
    h_end = pref.get("hour_end")
    val = pref.get("value")

    items = teacher_slots.get(tid, []) if tid is not None else group_slots.get(gid, [])
    if not items:
        return True, 0, ""

    if ptype == "avoid_day" and day is not None:
        bad = sum(1 for d, _ in items if d == day)
        return bad == 0, bad, f"{bad} sesion(es) en dia evitado ({day})"

    if ptype == "prefer_day" and day is not None:
        on_day = sum(1 for d, _ in items if d == day)
        return on_day > 0, 0 if on_day > 0 else 1, "sin sesiones en dia preferido"

    if ptype == "avoid_time_range" and h_start is not None and h_end is not None:
        bad = sum(
            1 for d, h in items
            if (day is None or d == day) and h_start <= h <= h_end
        )
        return bad == 0, bad, f"{bad} sesion(es) en franja evitada ({h_start}-{h_end})"

    if ptype == "prefer_time_range" and h_start is not None and h_end is not None:
        bad = sum(
            1 for d, h in items
            if (day is None or d == day) and not (h_start <= h <= h_end)
        )
        return bad == 0, bad, f"{bad} sesion(es) fuera de franja preferida ({h_start}-{h_end})"

    if ptype == "avoid_early":
        limit = int(h_end) if h_end is not None else 1
        bad = sum(1 for _, h in items if h <= limit)
        return bad == 0, bad, f"{bad} sesion(es) en primeras horas"

    if ptype == "avoid_late":
        limit = int(h_start) if h_start is not None else 14
        bad = sum(1 for _, h in items if h >= limit)
        return bad == 0, bad, f"{bad} sesion(es) en ultimas horas"

    if ptype == "max_daily_hours" and val is not None:
        limit = int(val)
        by_day = Counter(d for d, _ in items)
        excess = sum(max(0, cnt - limit) for cnt in by_day.values())
        return excess == 0, excess, f"exceso de {excess} hora(s) diarias sobre limite {limit}"

    if ptype == "prefer_consecutive":
        by_day_h: Dict[int, List[int]] = defaultdict(list)
        for d, h in items:
            by_day_h[d].append(h)
        gaps = sum(_compute_daily_gaps(sorted(hs), break_hours) for hs in by_day_h.values())
        return gaps == 0, gaps, f"{gaps} hueco(s) en preferencia de clases consecutivas"

    return True, 0, ""


def compute_stability(
    baseline_assignments: List[Dict[str, Any]],
    new_assignments: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Measure I4 stability: how many sessions moved compared to baseline schedule."""
    base_by_course: Dict[int, Counter] = defaultdict(Counter)
    new_by_course: Dict[int, Counter] = defaultdict(Counter)

    for a in baseline_assignments:
        slot = int(a.get("slot", a.get("start_slot", -1)))
        base_by_course[int(a["course_id"])][(slot, int(a["room_id"]))] += 1

    for a in new_assignments:
        slot = int(a.get("slot", a.get("start_slot", -1)))
        new_by_course[int(a["course_id"])][(slot, int(a["room_id"]))] += 1

    total_base = len(baseline_assignments)
    kept_exact = 0
    kept_same_slot = 0

    all_cids = set(base_by_course.keys()) | set(new_by_course.keys())
    for cid in all_cids:
        b_cnt = base_by_course[cid]
        n_cnt = new_by_course[cid]
        kept_exact += sum((b_cnt & n_cnt).values())

        b_slots = Counter(s for (s, _) in b_cnt.elements())
        n_slots = Counter(s for (s, _) in n_cnt.elements())
        kept_same_slot += sum((b_slots & n_slots).values())

    moved_sessions = max(0, total_base - kept_same_slot)
    moved_room_or_slot = max(0, total_base - kept_exact)
    stability_pct = round(100.0 * kept_same_slot / total_base, 2) if total_base else 100.0

    return {
        "baseline_total_sessions": total_base,
        "kept_same_slot": kept_same_slot,
        "kept_exact_slot_and_room": kept_exact,
        "moved_sessions": moved_sessions,
        "moved_slot_or_room": moved_room_or_slot,
        "stability_pct": stability_pct,
    }


def validate_schedule(
    instance: Dict[str, Any],
    assignments: List[Dict[str, Any]],
    scenario: str = "C",
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Validate a schedule against all hard and soft constraints.

    Returns a standardized report used by all solvers, benchmark, and R6 explainer.
    """
    inst = normalize_instance(instance)
    meta = inst["metadata"]
    days = meta["days"]
    time_slots = meta["time_slots"]
    slots_per_day = len(time_slots)
    num_days = len(days)
    total_slots = slots_per_day * num_days
    break_hours = set(meta["break_hours"])
    weights = SCENARIO_WEIGHTS.get(scenario.upper(), SCENARIO_WEIGHTS["C"])

    teachers = {t["id"]: t for t in inst["teachers"]}
    rooms = {r["id"]: r for r in inst["rooms"]}
    groups = {g["id"]: g for g in inst["groups"]}
    courses = {c["id"]: c for c in inst["courses"]}

    hard_counts: Dict[str, int] = {
        "teacher_conflict": 0,
        "group_conflict": 0,
        "room_conflict": 0,
        "teacher_availability": 0,
        "room_availability": 0,
        "room_capacity": 0,
        "missing_or_extra_sessions": 0,
        "hard_preference": 0,
        "invalid_reference": 0,
    }
    conflicts: List[Dict[str, Any]] = []

    teacher_slot_map: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    group_slot_map: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    room_slot_map: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    course_session_count: Counter = Counter()
    course_day_count: Dict[Tuple[int, int], int] = Counter()

    group_day_hours: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    teacher_day_hours: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    teacher_all_slots: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
    group_all_slots: Dict[int, List[Tuple[int, int]]] = defaultdict(list)

    room_type_mismatches = 0

    for idx, a in enumerate(assignments):
        cid = int(a.get("course_id", -1))
        rid = int(a.get("room_id", -1))
        slot = int(a.get("slot", a.get("start_slot", -1)))

        if cid not in courses or rid not in rooms or not (0 <= slot < total_slots):
            hard_counts["invalid_reference"] += 1
            conflicts.append({
                "type": "invalid_reference",
                "severity": "hard",
                "message": f"Asignacion #{idx} tiene curso ({cid}), aula ({rid}) o franja ({slot}) invalida.",
            })
            continue

        course = courses[cid]
        room = rooms[rid]
        tid = int(a.get("teacher_id", course["teacher_id"]))
        gid = int(a.get("group_id", course["group_id"]))
        day, hour = slot_to_day_hour(slot, slots_per_day)

        course_session_count[cid] += 1
        course_day_count[(cid, day)] += 1
        teacher_slot_map[(tid, slot)].append(cid)
        group_slot_map[(gid, slot)].append(cid)
        room_slot_map[(rid, slot)].append(cid)
        group_day_hours[(gid, day)].append(hour)
        teacher_day_hours[(tid, day)].append(hour)
        teacher_all_slots[tid].append((day, hour))
        group_all_slots[gid].append((day, hour))

        # Break slot check
        if hour in break_hours:
            hard_counts["room_availability"] += 1
            conflicts.append({
                "type": "room_availability",
                "severity": "hard",
                "course_id": cid,
                "slot": slot,
                "message": f"{course['name']} asignada en receso ({days[day]} {time_slots[hour]}).",
            })

        # Room availability & shared busy check
        if slot in room["unavailable_slots"] or slot in room["shared_busy_slots"]:
            hard_counts["room_availability"] += 1
            reason = "ocupada por otro programa" if slot in room["shared_busy_slots"] else "no disponible"
            conflicts.append({
                "type": "room_availability",
                "severity": "hard",
                "room_id": rid,
                "course_id": cid,
                "slot": slot,
                "message": f"Aula {room['name']} {reason} en {days[day]} {time_slots[hour]} ({course['name']}).",
            })

        # Teacher availability & shared busy check
        teacher = teachers.get(tid)
        if teacher:
            if slot in teacher["unavailable_slots"] or slot in teacher["shared_busy_slots"]:
                hard_counts["teacher_availability"] += 1
                reason = "ocupado en otro programa" if slot in teacher["shared_busy_slots"] else "no disponible"
                conflicts.append({
                    "type": "teacher_availability",
                    "severity": "hard",
                    "teacher_id": tid,
                    "course_id": cid,
                    "slot": slot,
                    "message": f"Docente {teacher['name']} {reason} en {days[day]} {time_slots[hour]} ({course['name']}).",
                })

        # Room capacity check
        if course["students"] > room["capacity"]:
            hard_counts["room_capacity"] += 1
            conflicts.append({
                "type": "room_capacity",
                "severity": "hard",
                "room_id": rid,
                "course_id": cid,
                "message": f"Capacidad insuficiente en {room['name']} ({room['capacity']}) para {course['name']} ({course['students']} alumnos).",
            })

        # Soft: room type mismatch (aula vs laboratorio)
        req_type = course.get("required_room_type", "any")
        if req_type in ("aula", "laboratorio") and room["room_type"] != req_type:
            room_type_mismatches += 1

    # Teacher conflicts
    for (tid, slot), cids in teacher_slot_map.items():
        if len(cids) > 1:
            extra = len(cids) - 1
            hard_counts["teacher_conflict"] += extra
            d, h = slot_to_day_hour(slot, slots_per_day)
            tname = teachers.get(tid, {}).get("name", f"Docente {tid}")
            cnames = ", ".join(courses[c]["name"] for c in cids)
            conflicts.append({
                "type": "teacher_conflict",
                "severity": "hard",
                "teacher_id": tid,
                "slot": slot,
                "message": f"Choque docente: {tname} tiene {len(cids)} clases simultaneas en {days[d]} {time_slots[h]} ({cnames}).",
            })

    # Group conflicts
    for (gid, slot), cids in group_slot_map.items():
        if len(cids) > 1:
            extra = len(cids) - 1
            hard_counts["group_conflict"] += extra
            d, h = slot_to_day_hour(slot, slots_per_day)
            gname = groups.get(gid, {}).get("name", f"Grupo {gid}")
            cnames = ", ".join(courses[c]["name"] for c in cids)
            conflicts.append({
                "type": "group_conflict",
                "severity": "hard",
                "group_id": gid,
                "slot": slot,
                "message": f"Choque grupo: {gname} tiene {len(cids)} clases simultaneas en {days[d]} {time_slots[h]} ({cnames}).",
            })

    # Room conflicts
    for (rid, slot), cids in room_slot_map.items():
        if len(cids) > 1:
            extra = len(cids) - 1
            hard_counts["room_conflict"] += extra
            d, h = slot_to_day_hour(slot, slots_per_day)
            rname = rooms.get(rid, {}).get("name", f"Aula {rid}")
            conflicts.append({
                "type": "room_conflict",
                "severity": "hard",
                "room_id": rid,
                "slot": slot,
                "message": f"Choque aula: {rname} aloja {len(cids)} grupos a la vez en {days[d]} {time_slots[h]}.",
            })

    # Missing or extra sessions per course
    for cid, course in courses.items():
        expected = course["weekly_sessions"]
        actual = course_session_count.get(cid, 0)
        if actual != expected:
            diff = abs(expected - actual)
            hard_counts["missing_or_extra_sessions"] += diff
            conflicts.append({
                "type": "missing_or_extra_sessions",
                "severity": "hard",
                "course_id": cid,
                "message": f"{course['name']} (Grupo {groups.get(course['group_id'], {}).get('name', course['group_id'])}): {actual}/{expected} sesiones asignadas.",
            })

    # Soft metrics: student idle hours & long days
    student_idle_total = 0
    student_idle_by_group: Dict[str, int] = defaultdict(int)
    student_long_day_excess = 0

    for (gid, day), hrs in group_day_hours.items():
        hs = sorted(hrs)
        gaps = _compute_daily_gaps(hs, break_hours)
        student_idle_total += gaps
        gname = groups.get(gid, {}).get("name", str(gid))
        student_idle_by_group[gname] += gaps
        max_dh = groups.get(gid, {}).get("max_daily_hours", 7)
        if len(hs) > max_dh:
            student_long_day_excess += len(hs) - max_dh

    # Soft metrics: teacher idle hours & daily load balance
    teacher_idle_total = 0
    teacher_idle_by_teacher: Dict[str, int] = defaultdict(int)
    teacher_daily_counts: Dict[int, List[int]] = defaultdict(list)

    for (tid, day), hrs in teacher_day_hours.items():
        hs = sorted(hrs)
        gaps = _compute_daily_gaps(hs, break_hours)
        teacher_idle_total += gaps
        tname = teachers.get(tid, {}).get("name", str(tid))
        teacher_idle_by_teacher[tname] += gaps
        teacher_daily_counts[tid].append(len(hs))

    teacher_load_imbalance = 0
    for tid, counts in teacher_daily_counts.items():
        if len(counts) > 1:
            spread = max(counts) - min(counts)
            if spread > 2:
                teacher_load_imbalance += spread - 2

    # Soft metric: course weekly spread (clumping on same day)
    course_spread_penalty = 0
    for cid, course in courses.items():
        ideal_per_day = max(1, math.ceil(course["weekly_sessions"] / max(1, num_days)))
        for d in range(num_days):
            cnt = course_day_count.get((cid, d), 0)
            if cnt > ideal_per_day:
                course_spread_penalty += cnt - ideal_per_day

    # Preferences (approved only)
    approved_prefs = [p for p in inst["preferences"] if p.get("approved", True)]
    soft_pref_total = 0
    soft_pref_satisfied = 0
    soft_pref_penalty_units = 0

    for pref in approved_prefs:
        sat, v_cnt, detail = _check_preference(pref, teacher_all_slots, group_all_slots, break_hours)
        if pref.get("hard", False):
            if not sat:
                hard_counts["hard_preference"] += max(1, v_cnt)
                conflicts.append({
                    "type": "hard_preference",
                    "severity": "hard",
                    "preference_id": pref["id"],
                    "message": f"Restriccion dura '{pref.get('source_text') or pref['type']}' incumplida: {detail}.",
                })
        else:
            soft_pref_total += 1
            if sat:
                soft_pref_satisfied += 1
            else:
                soft_pref_penalty_units += max(1, v_cnt) * max(1, int(pref.get("weight", 10)) // 5)
                conflicts.append({
                    "type": "soft_preference",
                    "severity": "soft",
                    "preference_id": pref["id"],
                    "message": f"Preferencia '{pref.get('source_text') or pref['type']}' no cumplida: {detail}.",
                })

    prefs_pct = round(100.0 * soft_pref_satisfied / soft_pref_total, 2) if soft_pref_total > 0 else 100.0

    # Total hard & weighted soft penalty
    total_hard = sum(hard_counts.values())
    soft_breakdown = {
        "student_idle": student_idle_total * weights["student_idle"],
        "student_long_day": student_long_day_excess * weights["student_long_day"],
        "course_spread": course_spread_penalty * weights["course_spread"],
        "teacher_idle": teacher_idle_total * weights["teacher_idle"],
        "teacher_load_balance": teacher_load_imbalance * weights["teacher_load_balance"],
        "room_type_mismatch": room_type_mismatches * weights["room_type_mismatch"],
        "preference_violation": soft_pref_penalty_units * weights["preference_violation"],
    }
    total_soft_penalty = sum(soft_breakdown.values())

    report: Dict[str, Any] = {
        "feasible": total_hard == 0,
        "scenario": scenario.upper(),
        "hard_violations_total": total_hard,
        "hard_violations_by_type": hard_counts,
        "soft_penalty_total": total_soft_penalty,
        "soft_penalty_breakdown": soft_breakdown,
        "metrics": {
            "total_sessions_expected": sum(c["weekly_sessions"] for c in inst["courses"]),
            "total_sessions_assigned": len(assignments),
            "student_idle_hours": student_idle_total,
            "student_idle_avg_per_group": round(student_idle_total / max(1, len(groups)), 2),
            "student_long_day_excess": student_long_day_excess,
            "teacher_idle_hours": teacher_idle_total,
            "teacher_idle_avg_per_teacher": round(teacher_idle_total / max(1, len(teachers)), 2),
            "teacher_load_imbalance": teacher_load_imbalance,
            "course_spread_excess": course_spread_penalty,
            "room_type_mismatches": room_type_mismatches,
            "preferences_total": soft_pref_total,
            "preferences_satisfied": soft_pref_satisfied,
            "preferences_satisfied_pct": prefs_pct,
        },
        "student_idle_by_group": dict(student_idle_by_group),
        "teacher_idle_by_teacher": dict(teacher_idle_by_teacher),
        "conflicts": conflicts[:100],
        "conflicts_total": len(conflicts),
    }

    if baseline_assignments is not None:
        report["stability"] = compute_stability(baseline_assignments, assignments)

    return report
