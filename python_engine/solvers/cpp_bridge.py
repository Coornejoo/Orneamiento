"""Bridge to run and validate the user's existing C++ backtracking solver (backend/solver.exe)."""

from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any, Dict, List, Optional

from ..schema import normalize_instance
from ..validator import validate_schedule


def _default_solver_exe() -> str:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, "backend", "solver.exe")


def solve_cpp_legacy(
    instance: Dict[str, Any],
    scenario: str = "C",
    time_limit_seconds: float = 15.0,
    solver_exe: Optional[str] = None,
    baseline_assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run existing backend/solver.exe on a common-schema instance and validate output.

    Because the original C++ solver models each group as a virtual room, this bridge
    maps each C++ group assignment to a free physical room at that slot so it can be
    fairly evaluated by the official common validator.
    """
    t0 = time.perf_counter()
    inst = normalize_instance(instance)
    exe = solver_exe or _default_solver_exe()

    if not os.path.exists(exe):
        val = validate_schedule(inst, [], scenario=scenario, baseline_assignments=baseline_assignments)
        return {
            "method": "cpp_backtracking_legacy",
            "scenario": scenario.upper(),
            "status": "SOLVER_EXE_NOT_FOUND",
            "elapsed_seconds": 0.0,
            "assignments": [],
            "validation": val,
        }

    # Build legacy C++ protocol (groups act as rooms in solver.cpp)
    lines: List[str] = []
    for t in inst["teachers"]:
        safe_name = t["name"].replace(" ", "_")
        lines.append(f"TEACHER {t['id']} {safe_name}")

    for g in inst["groups"]:
        safe_name = g["name"].replace(" ", "_")
        lines.append(f"ROOM {g['id']} {safe_name} {g['students']} {g['id']}")

    for c in inst["courses"]:
        safe_name = c["name"].replace(" ", "_")
        lines.append(
            f"COURSE {c['id']} {safe_name} {c['teacher_id']} {c['students']} {c['weekly_sessions']} {c['group_id']}"
        )

    for t in inst["teachers"]:
        blocked = set(t["unavailable_slots"]) | set(t["shared_busy_slots"])
        for s in sorted(blocked):
            lines.append(f"CONSTRAINT {t['id']} {s}")

    lines.append("END\n")
    payload = "\n".join(lines)

    try:
        proc = subprocess.run(
            [exe],
            input=payload,
            text=True,
            capture_output=True,
            timeout=max(1.0, float(time_limit_seconds)),
        )
    except subprocess.TimeoutExpired:
        elapsed = round(time.perf_counter() - t0, 4)
        val = validate_schedule(inst, [], scenario=scenario, baseline_assignments=baseline_assignments)
        return {
            "method": "cpp_backtracking_legacy",
            "scenario": scenario.upper(),
            "status": "TIMEOUT",
            "elapsed_seconds": elapsed,
            "assignments": [],
            "validation": val,
        }

    elapsed = round(time.perf_counter() - t0, 4)
    assignments: List[Dict[str, Any]] = []
    status = "INFEASIBLE"

    if proc.returncode == 0 and proc.stdout.strip():
        try:
            raw = json.loads(proc.stdout.strip())
            if "schedule" in raw:
                status = "FEASIBLE"
                course_map = {c["id"]: c for c in inst["courses"]}
                room_blocked = {
                    r["id"]: set(r["unavailable_slots"]) | set(r["shared_busy_slots"])
                    for r in inst["rooms"]
                }
                used_phys: set[tuple[int, int]] = set()

                for item in raw["schedule"]:
                    cid = int(item["course_id"])
                    slot = int(item["start_slot"])
                    c = course_map.get(cid)
                    if not c:
                        continue
                    req_type = c.get("required_room_type", "any")
                    # Pick best available physical room
                    compat = [r for r in inst["rooms"] if r["capacity"] >= c["students"]]
                    compat.sort(key=lambda r: (r["room_type"] != req_type, r["id"]))
                    chosen_rid = inst["rooms"][0]["id"] if inst["rooms"] else 1
                    for r in compat:
                        if slot not in room_blocked[r["id"]] and (r["id"], slot) not in used_phys:
                            chosen_rid = r["id"]
                            used_phys.add((r["id"], slot))
                            break
                    assignments.append({
                        "course_id": cid,
                        "group_id": c["group_id"],
                        "teacher_id": c["teacher_id"],
                        "room_id": chosen_rid,
                        "slot": slot,
                        "start_slot": slot,
                    })
        except json.JSONDecodeError:
            status = "PARSE_ERROR"

    validation = validate_schedule(inst, assignments, scenario=scenario, baseline_assignments=baseline_assignments)
    return {
        "method": "cpp_backtracking_legacy",
        "scenario": scenario.upper(),
        "status": status,
        "elapsed_seconds": elapsed,
        "assignments": assignments,
        "validation": validation,
    }
