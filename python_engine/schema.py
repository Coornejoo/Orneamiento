"""Common JSON schema, constants, React-payload adapter, and anonymizer."""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Tuple

DAYS: List[str] = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"]

TIME_SLOTS: List[str] = [
    "07:00 - 07:55",
    "07:55 - 08:50",
    "08:50 - 09:45",
    "09:45 - 10:40",
    "10:40 - 11:10 (Receso)",
    "11:10 - 12:05",
    "12:05 - 13:00",
    "13:00 - 13:55",
    "13:55 - 14:00 (Receso)",
    "14:00 - 14:55",
    "14:55 - 15:50",
    "15:50 - 16:45",
    "16:45 - 17:40",
    "17:40 - 18:00 (Receso)",
    "18:00 - 18:55",
    "18:55 - 19:50",
    "19:50 - 20:45",
]

BREAK_HOURS: List[int] = [4, 8, 13]
SLOTS_PER_DAY: int = len(TIME_SLOTS)  # 17
NUM_DAYS: int = len(DAYS)             # 5
TOTAL_SLOTS: int = SLOTS_PER_DAY * NUM_DAYS  # 85

SCENARIO_WEIGHTS: Dict[str, Dict[str, int]] = {
    # A: prioriza a los estudiantes (menos huecos y jornadas excesivas de grupo)
    "A": {
        "student_idle": 12,
        "student_long_day": 10,
        "course_spread": 8,
        "teacher_idle": 3,
        "teacher_load_balance": 2,
        "room_type_mismatch": 5,
        "preference_violation": 4,
    },
    # B: prioriza a los docentes (menos huecos docentes, equilibrio de carga, preferencias)
    "B": {
        "student_idle": 3,
        "student_long_day": 3,
        "course_spread": 4,
        "teacher_idle": 12,
        "teacher_load_balance": 10,
        "room_type_mismatch": 4,
        "preference_violation": 12,
    },
    # C: equilibrio entre estudiantes, docentes y uso de aulas/labs
    "C": {
        "student_idle": 7,
        "student_long_day": 6,
        "course_spread": 6,
        "teacher_idle": 7,
        "teacher_load_balance": 6,
        "room_type_mismatch": 6,
        "preference_violation": 7,
    },
}


def slot_to_day_hour(slot: int, slots_per_day: int = SLOTS_PER_DAY) -> Tuple[int, int]:
    return slot // slots_per_day, slot % slots_per_day


def day_hour_to_slot(day: int, hour: int, slots_per_day: int = SLOTS_PER_DAY) -> int:
    return day * slots_per_day + hour


def valid_hours(meta: Dict[str, Any]) -> List[int]:
    slots_per_day = len(meta.get("time_slots", TIME_SLOTS))
    breaks = set(meta.get("break_hours", BREAK_HOURS))
    return [h for h in range(slots_per_day) if h not in breaks]


def valid_slots(meta: Dict[str, Any]) -> List[int]:
    num_days = len(meta.get("days", DAYS))
    slots_per_day = len(meta.get("time_slots", TIME_SLOTS))
    v_hours = valid_hours(meta)
    return [d * slots_per_day + h for d in range(num_days) for h in v_hours]


def default_physical_rooms(num_groups: int = 10) -> List[Dict[str, Any]]:
    """Build realistic default ITIID physical rooms + labs when none are provided."""
    rooms: List[Dict[str, Any]] = []
    num_aulas = max(6, num_groups)
    num_labs = max(4, math.ceil(num_groups * 0.5))
    rid = 1
    for i in range(1, num_aulas + 1):
        rooms.append({
            "id": rid,
            "name": f"Aula A-{100 + i}",
            "capacity": 35,
            "room_type": "aula",
            "equipment": ["pizarron", "proyector"],
            "unavailable_slots": [],
            "shared_busy_slots": [],
        })
        rid += 1
    for i in range(1, num_labs + 1):
        rooms.append({
            "id": rid,
            "name": f"Lab L-{i:02d}",
            "capacity": 35,
            "room_type": "laboratorio",
            "equipment": ["computadoras", "proyector", "red"],
            "unavailable_slots": [],
            "shared_busy_slots": [],
        })
        rid += 1
    return rooms


LAB_KEYWORDS = (
    "programación", "programacion", "redes", "bases de datos", "web", "móviles",
    "moviles", "sistemas operativos", "electrónica", "electronica", "servidores",
    "inteligencia artificial", "forense", "cosas", "ciencia de datos", "seguridad",
    "estructura de datos", "conmutación", "conmutacion", "software",
)


def infer_room_type(course_name: str) -> str:
    low = course_name.lower()
    return "laboratorio" if any(k in low for k in LAB_KEYWORDS) else "aula"


def normalize_instance(instance: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure an instance conforms to the common JSON schema with clean defaults."""
    inst = copy.deepcopy(instance)
    meta = inst.setdefault("metadata", {})
    meta.setdefault("instance_id", "custom_instance")
    meta.setdefault("program", "ITIID")
    meta.setdefault("days", list(DAYS))
    meta.setdefault("time_slots", list(TIME_SLOTS))
    meta.setdefault("break_hours", list(BREAK_HOURS))
    meta.setdefault("anonymized", False)

    slots_per_day = len(meta["time_slots"])
    num_days = len(meta["days"])
    total_slots = slots_per_day * num_days

    # Normalize teachers (also supports React availability dict)
    norm_teachers = []
    for t in inst.get("teachers", []):
        unavail = set(int(s) for s in t.get("unavailable_slots", []) if 0 <= int(s) < total_slots)
        if "availability" in t and isinstance(t["availability"], dict) and t["availability"]:
            # React stores available slots as {DayName: {TimeSlotStr: true}}
            avail_map = t["availability"]
            has_any_true = any(
                bool(v) for day_dict in avail_map.values() if isinstance(day_dict, dict) for v in day_dict.values()
            )
            if has_any_true:
                for d_idx, d_name in enumerate(meta["days"]):
                    day_avail = avail_map.get(d_name, {})
                    for h_idx, h_label in enumerate(meta["time_slots"]):
                        if h_idx in meta["break_hours"]:
                            continue
                        if not day_avail.get(h_label, False):
                            unavail.add(d_idx * slots_per_day + h_idx)
        shared_busy = sorted(set(int(s) for s in t.get("shared_busy_slots", []) if 0 <= int(s) < total_slots))
        norm_teachers.append({
            "id": int(t["id"]),
            "name": str(t["name"]),
            "unavailable_slots": sorted(unavail),
            "shared_busy_slots": shared_busy,
            "max_daily_hours": int(t.get("max_daily_hours", 8)),
        })
    inst["teachers"] = norm_teachers

    # Normalize groups
    norm_groups = []
    for g in inst.get("groups", []):
        norm_groups.append({
            "id": int(g["id"]),
            "name": str(g["name"]),
            "cuatrimestre": int(g.get("cuatrimestre", int(g["id"]) // 100 if int(g["id"]) >= 100 else 1)),
            "students": int(g.get("students", g.get("capacity", 30))),
            "max_daily_hours": int(g.get("max_daily_hours", 7)),
        })
    inst["groups"] = norm_groups

    # Normalize rooms
    rooms = inst.get("rooms", [])
    if not rooms:
        rooms = default_physical_rooms(len(norm_groups) or 6)
    norm_rooms = []
    for r in rooms:
        norm_rooms.append({
            "id": int(r["id"]),
            "name": str(r["name"]),
            "capacity": int(r.get("capacity", 35)),
            "room_type": str(r.get("room_type", "aula")).lower(),
            "equipment": list(r.get("equipment", [])),
            "unavailable_slots": sorted(set(int(s) for s in r.get("unavailable_slots", []) if 0 <= int(s) < total_slots)),
            "shared_busy_slots": sorted(set(int(s) for s in r.get("shared_busy_slots", []) if 0 <= int(s) < total_slots)),
        })
    inst["rooms"] = norm_rooms

    # Normalize courses
    group_map = {g["id"]: g for g in norm_groups}
    norm_courses = []
    for c in inst.get("courses", []):
        gid = int(c.get("group_id", c.get("cuatrimestre", 1)))
        ws = int(c.get("weekly_sessions", c.get("duration", 1)))
        students = int(c.get("students", group_map.get(gid, {}).get("students", 30)))
        default_max_day = max(1, math.ceil(ws / max(1, num_days)))
        # Allow up to 2 sessions/day if weekly_sessions > num_days
        max_per_day = int(c.get("max_sessions_per_day", max(default_max_day, 2 if ws > num_days else 1)))
        norm_courses.append({
            "id": int(c["id"]),
            "code": str(c.get("code", f"C-{c['id']}")),
            "name": str(c["name"]),
            "cuatrimestre": int(c.get("cuatrimestre", group_map.get(gid, {}).get("cuatrimestre", 1))),
            "group_id": gid,
            "teacher_id": int(c["teacher_id"]) if c.get("teacher_id") is not None else 0,
            "weekly_sessions": ws,
            "students": students,
            "required_room_type": str(c.get("required_room_type", infer_room_type(str(c["name"])))).lower(),
            "max_sessions_per_day": max_per_day,
        })
    inst["courses"] = norm_courses

    # Normalize preferences
    norm_prefs = []
    for idx, p in enumerate(inst.get("preferences", [])):
        norm_prefs.append({
            "id": str(p.get("id", f"pref_{idx + 1}")),
            "teacher_id": int(p["teacher_id"]) if p.get("teacher_id") is not None else None,
            "group_id": int(p["group_id"]) if p.get("group_id") is not None else None,
            "type": str(p["type"]),
            "day": int(p["day"]) if p.get("day") is not None else None,
            "hour_start": int(p["hour_start"]) if p.get("hour_start") is not None else None,
            "hour_end": int(p["hour_end"]) if p.get("hour_end") is not None else None,
            "value": p.get("value"),
            "weight": int(p.get("weight", 10)),
            "hard": bool(p.get("hard", False)),
            "approved": bool(p.get("approved", True)),
            "source_text": str(p.get("source_text", "")),
        })
    inst["preferences"] = norm_prefs

    return inst


def from_react_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Convert existing React/Node /api/solve payload into the common JSON schema."""
    if "groups" in payload and "metadata" in payload:
        return normalize_instance(payload)

    raw_teachers = payload.get("teachers", [])
    raw_rooms = payload.get("rooms", [])       # In legacy React, these are virtual groups (1-1, 3-1, ...)
    raw_courses = payload.get("courses", [])
    raw_constraints = payload.get("constraints", [])
    physical_rooms = payload.get("physical_rooms")
    preferences = payload.get("preferences", [])

    # Merge explicit constraints (teacher_id, slot_id) into teacher unavailable_slots
    extra_unavail: Dict[int, List[int]] = {}
    for con in raw_constraints:
        tid = int(con["teacher_id"])
        extra_unavail.setdefault(tid, []).append(int(con["slot_id"]))

    teachers = []
    for t in raw_teachers:
        tid = int(t["id"])
        t_copy = dict(t)
        t_copy["unavailable_slots"] = list(set(t.get("unavailable_slots", []) + extra_unavail.get(tid, [])))
        teachers.append(t_copy)

    # Legacy React `rooms` represent student groups
    groups = []
    for r in raw_rooms:
        gid = int(r.get("group_id", r["id"]))
        groups.append({
            "id": gid,
            "name": str(r["name"]),
            "cuatrimestre": gid // 100 if gid >= 100 else 1,
            "students": int(r.get("capacity", 35)),
            "max_daily_hours": 7,
        })

    # Physical rooms: use provided or auto-generate sufficient classrooms + labs
    rooms = physical_rooms if physical_rooms else default_physical_rooms(len(groups))

    # Filter courses with valid teachers and reasonable weekly_sessions (< 35 excludes 40-hour estadías)
    courses = []
    for c in raw_courses:
        ws = int(c.get("weekly_sessions", c.get("duration", 1)))
        if not c.get("teacher_id") or ws > 15:
            continue
        courses.append({
            "id": int(c["id"]),
            "name": str(c["name"]),
            "cuatrimestre": int(c.get("cuatrimestre", 1)),
            "group_id": int(c.get("group_id", c.get("cuatrimestre", 1))),
            "teacher_id": int(c["teacher_id"]),
            "weekly_sessions": ws,
            "students": int(c.get("students", 30)),
            "required_room_type": str(c.get("required_room_type", infer_room_type(str(c["name"])))),
        })

    return normalize_instance({
        "metadata": {"instance_id": "react_live", "program": "ITIID"},
        "teachers": teachers,
        "rooms": rooms,
        "groups": groups,
        "courses": courses,
        "preferences": preferences,
    })


def anonymize_instance(instance: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Dict[str, str]]]:
    """Anonymize teacher, group, and room names before sharing or sending to external LLMs."""
    inst = normalize_instance(instance)
    mapping: Dict[str, Dict[str, str]] = {"teachers": {}, "rooms": {}, "groups": {}}

    for idx, t in enumerate(inst["teachers"], start=1):
        alias = f"Docente_{idx:02d}"
        mapping["teachers"][alias] = t["name"]
        t["name"] = alias

    for idx, r in enumerate(inst["rooms"], start=1):
        prefix = "Lab" if r["room_type"] == "laboratorio" else "Aula"
        alias = f"{prefix}_{idx:02d}"
        mapping["rooms"][alias] = r["name"]
        r["name"] = alias

    for idx, g in enumerate(inst["groups"], start=1):
        alias = f"Grupo_{g['cuatrimestre']}_{idx:02d}"
        mapping["groups"][alias] = g["name"]
        g["name"] = alias

    inst["metadata"]["anonymized"] = True
    return inst, mapping
