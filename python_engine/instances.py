"""Kit Comun: I1 (ITC-2007 .ctt parser & sample), I2 (1 cuatrimestre ITIID), I3 (ITIID completo + shared), I4 (change scenario), and R5 annotated preferences."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from .excel_io import generate_excel_template
from .schema import BREAK_HOURS, DAYS, TIME_SLOTS, anonymize_instance, infer_room_type, normalize_instance

# ---------- I1: ITC-2007 (.ctt) Parser & Built-in Sample ----------
SAMPLE_ITC2007_CTT = """Name: ITC2007_Sample_ITIID
Courses: 10
Rooms: 4
Days: 5
Periods_per_day: 6
Curricula: 3
Constraints: 4

COURSES:
c001 t01 4 3 30
c002 t02 3 3 30
c003 t03 4 4 28
c004 t04 3 3 28
c005 t01 3 3 32
c006 t05 4 4 32
c007 t02 3 3 25
c008 t03 3 3 25
c009 t04 3 3 25
c010 t05 3 3 30

ROOMS:
rA 35
rB 35
rC 30
rLab 35

CURRICULA:
q1 4 c001 c002 c003 c004
q2 3 c005 c006 c002
q3 4 c007 c008 c009 c010

UNAVAILABILITY_CONSTRAINTS:
c001 0 0
c001 0 1
c006 4 4
c006 4 5

END.
"""


def parse_itc2007_ctt(ctt_text: str, instance_id: str = "I1_itc2007") -> Dict[str, Any]:
    """Parse standard ITC-2007 Curriculum-Based Course Timetabling (.ctt) format into Common JSON."""
    lines = [ln.strip() for ln in ctt_text.splitlines() if ln.strip()]
    header: Dict[str, str] = {}
    section = ""
    raw_courses = []
    raw_rooms = []
    raw_curricula = []
    raw_unavail = []

    for ln in lines:
        if ln in ("COURSES:", "ROOMS:", "CURRICULA:", "UNAVAILABILITY_CONSTRAINTS:", "END."):
            section = ln
            continue
        if not section and ":" in ln:
            k, v = ln.split(":", 1)
            header[k.strip()] = v.strip()
        elif section == "COURSES:":
            raw_courses.append(ln.split())
        elif section == "ROOMS:":
            raw_rooms.append(ln.split())
        elif section == "CURRICULA:":
            raw_curricula.append(ln.split())
        elif section == "UNAVAILABILITY_CONSTRAINTS:":
            raw_unavail.append(ln.split())

    num_days = int(header.get("Days", 5))
    periods_per_day = int(header.get("Periods_per_day", 6))
    day_names = DAYS[:num_days] if num_days <= len(DAYS) else [f"Dia {i + 1}" for i in range(num_days)]
    slot_labels = [f"Bloque {i + 1}" for i in range(periods_per_day)]

    teacher_name_to_id: Dict[str, int] = {}
    teachers: List[Dict[str, Any]] = []
    for parts in raw_courses:
        tname = parts[1]
        if tname not in teacher_name_to_id:
            tid = len(teachers) + 1
            teacher_name_to_id[tname] = tid
            teachers.append({
                "id": tid,
                "name": f"Docente_{tname}",
                "unavailable_slots": [],
                "shared_busy_slots": [],
                "max_daily_hours": periods_per_day,
            })

    rooms: List[Dict[str, Any]] = []
    for idx, parts in enumerate(raw_rooms, start=1):
        rname = parts[0]
        cap = int(parts[1])
        rtype = "laboratorio" if "lab" in rname.lower() else "aula"
        rooms.append({
            "id": idx,
            "name": rname,
            "capacity": cap,
            "room_type": rtype,
            "equipment": ["computadoras"] if rtype == "laboratorio" else ["pizarron"],
            "unavailable_slots": [],
            "shared_busy_slots": [],
        })

    course_to_group: Dict[str, int] = {}
    groups: List[Dict[str, Any]] = []
    for idx, parts in enumerate(raw_curricula, start=1):
        gname = parts[0]
        c_codes = parts[2:]
        gid = 100 + idx
        groups.append({
            "id": gid,
            "name": gname,
            "cuatrimestre": idx,
            "students": 30,
            "max_daily_hours": max(4, periods_per_day - 1),
        })
        for code in c_codes:
            if code not in course_to_group:
                course_to_group[code] = gid

    unavail_by_course: Dict[str, List[int]] = {}
    for parts in raw_unavail:
        code, d, p = parts[0], int(parts[1]), int(parts[2])
        unavail_by_course.setdefault(code, []).append(d * periods_per_day + p)

    courses: List[Dict[str, Any]] = []
    t_map = {t["id"]: t for t in teachers}
    for idx, parts in enumerate(raw_courses, start=1):
        code, tname, lectures, min_days, students = parts[0], parts[1], int(parts[2]), int(parts[3]), int(parts[4])
        tid = teacher_name_to_id[tname]
        gid = course_to_group.get(code, groups[0]["id"] if groups else 101)
        if code in unavail_by_course:
            t_map[tid]["unavailable_slots"].extend(unavail_by_course[code])
        courses.append({
            "id": idx,
            "code": code,
            "name": f"Curso {code}",
            "cuatrimestre": (gid - 100) if gid > 100 else 1,
            "group_id": gid,
            "teacher_id": tid,
            "weekly_sessions": lectures,
            "students": students,
            "required_room_type": "any",
            "max_sessions_per_day": max(1, (lectures + min_days - 1) // max(1, min_days)),
        })

    return normalize_instance({
        "metadata": {
            "instance_id": instance_id,
            "program": "ITC-2007",
            "days": day_names,
            "time_slots": slot_labels,
            "break_hours": [],
            "anonymized": True,
        },
        "teachers": teachers,
        "rooms": rooms,
        "groups": groups,
        "courses": courses,
        "preferences": [],
    })


def _slots_from_day_hours(day_hours: Dict[int, List[int]]) -> List[int]:
    """Convert available hours per day into unavailable slot indices (excluding breaks)."""
    spd = len(TIME_SLOTS)
    breaks = set(BREAK_HOURS)
    unavail: List[int] = []
    for d in range(len(DAYS)):
        allowed = set(day_hours.get(d, []))
        for h in range(spd):
            if h in breaks:
                continue
            if h not in allowed:
                unavail.append(d * spd + h)
    return unavail


def build_itiid_i2_instance(anonymized: bool = False) -> Dict[str, Any]:
    """I2: Un cuatrimestre de ITIID (7o cuatrimestre, 2 grupos) con preferencias y recursos compartidos."""
    all_days_aft = {d: [9, 10, 11, 12, 14, 15, 16] for d in range(5)}
    all_days_mid = {d: [2, 3, 5, 6, 7, 9, 10, 11, 12] for d in range(5)}

    teachers = [
        {"id": 7, "name": "Adriana L. Trujillo", "unavailable_slots": _slots_from_day_hours(all_days_aft), "shared_busy_slots": [11, 28], "max_daily_hours": 6},
        {"id": 9, "name": "Juan M. Ornelas", "unavailable_slots": _slots_from_day_hours(all_days_aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 10, "name": "Manuel Ruiz M.", "unavailable_slots": _slots_from_day_hours(all_days_aft), "shared_busy_slots": [12], "max_daily_hours": 6},
        {"id": 11, "name": "Hugo E. Treviño", "unavailable_slots": _slots_from_day_hours(all_days_aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 13, "name": "Carlos Castillo", "unavailable_slots": _slots_from_day_hours(all_days_aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 18, "name": "M.I. Hugo O. Camargo", "unavailable_slots": _slots_from_day_hours(all_days_mid), "shared_busy_slots": [5, 22], "max_daily_hours": 6},
        {"id": 19, "name": "PA Habilidades", "unavailable_slots": _slots_from_day_hours(all_days_mid), "shared_busy_slots": [], "max_daily_hours": 6},
    ]

    rooms = [
        {"id": 1, "name": "Aula A-101", "capacity": 35, "room_type": "aula", "equipment": ["pizarron", "proyector"], "unavailable_slots": [], "shared_busy_slots": [9, 26]},
        {"id": 2, "name": "Aula A-102", "capacity": 35, "room_type": "aula", "equipment": ["pizarron", "proyector"], "unavailable_slots": [], "shared_busy_slots": []},
        {"id": 3, "name": "Lab L-01 IA", "capacity": 35, "room_type": "laboratorio", "equipment": ["computadoras", "proyector", "gpu"], "unavailable_slots": [], "shared_busy_slots": [10, 27]},
        {"id": 4, "name": "Lab L-02 Redes", "capacity": 35, "room_type": "laboratorio", "equipment": ["computadoras", "switches"], "unavailable_slots": [], "shared_busy_slots": []},
    ]

    groups = [
        {"id": 701, "name": "7-1", "cuatrimestre": 7, "students": 32, "max_daily_hours": 7},
        {"id": 702, "name": "7-2", "cuatrimestre": 7, "students": 29, "max_daily_hours": 7},
    ]

    base_subjects = [
        (37, "Inglés VI", 7, 5, "aula"),
        (38, "Habilidades Gerenciales", 19, 4, "aula"),
        (39, "Formulación de Proyectos de Tecnología", 9, 4, "aula"),
        (40, "Fundamentos de Inteligencia Artificial", 11, 6, "laboratorio"),
        (41, "Ética y Legislación en TI", 13, 4, "aula"),
        (42, "Optativa I", 18, 5, "laboratorio"),
        (43, "Seguridad Informática", 10, 5, "laboratorio"),
    ]

    courses = []
    for g in groups:
        for sid, sname, tid, ws, rtype in base_subjects:
            courses.append({
                "id": sid * 1000 + g["id"],
                "code": f"ITIID-{sid}-{g['name']}",
                "name": sname,
                "cuatrimestre": 7,
                "group_id": g["id"],
                "teacher_id": tid,
                "weekly_sessions": ws,
                "students": g["students"],
                "required_room_type": rtype,
                "max_sessions_per_day": 2,
            })

    preferences = [
        {
            "id": "pref_i2_1",
            "teacher_id": 11,
            "type": "avoid_late",
            "hour_start": 15,
            "hour_end": 16,
            "weight": 10,
            "hard": False,
            "approved": True,
            "source_text": "Prefiero evitar las ultimas horas de la noche (despues de las 18:55)",
        },
        {
            "id": "pref_i2_2",
            "teacher_id": 10,
            "type": "avoid_day",
            "day": 4,
            "weight": 10,
            "hard": False,
            "approved": True,
            "source_text": "De ser posible no asignarme clases los viernes",
        },
        {
            "id": "pref_i2_3",
            "teacher_id": 9,
            "type": "max_daily_hours",
            "value": 3,
            "weight": 10,
            "hard": False,
            "approved": True,
            "source_text": "Maximo 3 horas diarias de clase",
        },
    ]

    inst = normalize_instance({
        "metadata": {"instance_id": "I2_itiid_cuatri7", "program": "ITIID"},
        "teachers": teachers,
        "rooms": rooms,
        "groups": groups,
        "courses": courses,
        "preferences": preferences,
    })
    if anonymized:
        inst, _ = anonymize_instance(inst)
    return inst


def build_itiid_i3_instance(anonymized: bool = False) -> Dict[str, Any]:
    """I3: Todos los cuatrimestres activos de un periodo ITIID (1o, 3o, 5o, 7o, 9o) con recursos compartidos."""
    morn = {d: [0, 1, 2, 3, 5, 6, 7, 9] for d in range(5)}
    mid = {d: [1, 2, 3, 5, 6, 7, 9, 10, 11] for d in range(5)}
    aft = {d: [7, 9, 10, 11, 12, 14, 15, 16] for d in range(5)}
    full = {d: [0, 1, 2, 3, 5, 6, 7, 9, 10, 11, 12, 14, 15] for d in range(5)}

    teachers = [
        {"id": 1, "name": "Myriam Ornelas", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [0, 17], "max_daily_hours": 6},
        {"id": 2, "name": "Arturo Mascorro", "unavailable_slots": _slots_from_day_hours(full), "shared_busy_slots": [1, 18], "max_daily_hours": 6},
        {"id": 3, "name": "Carlos Orozco", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [2], "max_daily_hours": 6},
        {"id": 4, "name": "Erendia Gutierrez", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 6, "name": "Fernando Requena", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [3, 20], "max_daily_hours": 6},
        {"id": 7, "name": "Adriana L. Trujillo", "unavailable_slots": _slots_from_day_hours(aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 8, "name": "Alma Leticia", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 9, "name": "Juan M. Ornelas", "unavailable_slots": _slots_from_day_hours(aft), "shared_busy_slots": [9], "max_daily_hours": 6},
        {"id": 10, "name": "Manuel Ruiz M.", "unavailable_slots": _slots_from_day_hours(aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 11, "name": "Hugo E. Treviño", "unavailable_slots": _slots_from_day_hours(aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 12, "name": "Marina C. Flores", "unavailable_slots": _slots_from_day_hours(aft), "shared_busy_slots": [14], "max_daily_hours": 6},
        {"id": 14, "name": "Maribel A. Marin", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [5, 22], "max_daily_hours": 6},
        {"id": 16, "name": "Israel Pulido P.", "unavailable_slots": _slots_from_day_hours(full), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 17, "name": "Eduardo P. Gonzalez", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [6], "max_daily_hours": 6},
        {"id": 18, "name": "M.I. Hugo O. Camargo", "unavailable_slots": _slots_from_day_hours(aft), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 20, "name": "Omar Jasso Luna", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 21, "name": "Karla E. Vázquez", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 22, "name": "Alberto García", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 23, "name": "Alma Delia Amaya", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 25, "name": "José Fidencio", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 27, "name": "Hiram Herrera R.", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 28, "name": "Marco A. Nuño", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 29, "name": "Mario H. Rodríguez", "unavailable_slots": _slots_from_day_hours(mid), "shared_busy_slots": [], "max_daily_hours": 6},
        {"id": 31, "name": "Said P. Martagón", "unavailable_slots": _slots_from_day_hours(morn), "shared_busy_slots": [7, 24], "max_daily_hours": 6},
    ]

    rooms = [
        {"id": 1, "name": "Aula A-101", "capacity": 35, "room_type": "aula", "equipment": ["pizarron", "proyector"], "unavailable_slots": [], "shared_busy_slots": [0, 17, 34]},
        {"id": 2, "name": "Aula A-102", "capacity": 35, "room_type": "aula", "equipment": ["pizarron", "proyector"], "unavailable_slots": [], "shared_busy_slots": [1, 18]},
        {"id": 3, "name": "Aula A-103", "capacity": 35, "room_type": "aula", "equipment": ["pizarron", "proyector"], "unavailable_slots": [], "shared_busy_slots": []},
        {"id": 4, "name": "Aula A-104", "capacity": 35, "room_type": "aula", "equipment": ["pizarron", "proyector"], "unavailable_slots": [], "shared_busy_slots": [9, 26]},
        {"id": 5, "name": "Lab L-01 Comp", "capacity": 35, "room_type": "laboratorio", "equipment": ["computadoras", "proyector"], "unavailable_slots": [], "shared_busy_slots": [2, 19]},
        {"id": 6, "name": "Lab L-02 Redes", "capacity": 35, "room_type": "laboratorio", "equipment": ["computadoras", "switches"], "unavailable_slots": [], "shared_busy_slots": [10, 27]},
        {"id": 7, "name": "Lab L-03 IA", "capacity": 35, "room_type": "laboratorio", "equipment": ["computadoras", "gpu"], "unavailable_slots": [], "shared_busy_slots": []},
        {"id": 8, "name": "Lab L-04 IoT", "capacity": 35, "room_type": "laboratorio", "equipment": ["computadoras", "electronica"], "unavailable_slots": [], "shared_busy_slots": []},
    ]

    groups = [
        {"id": 101, "name": "1-1", "cuatrimestre": 1, "students": 34, "max_daily_hours": 7},
        {"id": 301, "name": "3-1", "cuatrimestre": 3, "students": 32, "max_daily_hours": 7},
        {"id": 501, "name": "5-1", "cuatrimestre": 5, "students": 30, "max_daily_hours": 7},
        {"id": 701, "name": "7-1", "cuatrimestre": 7, "students": 28, "max_daily_hours": 7},
        {"id": 901, "name": "9-1", "cuatrimestre": 9, "students": 26, "max_daily_hours": 7},
    ]

    curriculum = [
        (1, "Inglés I", 1, 101, 1, 5),
        (2, "Desarrollo Humano y Valores", 1, 101, 4, 4),
        (3, "Fundamentos Matemáticos", 1, 101, 3, 6),
        (4, "Fundamentos de Redes", 1, 101, 2, 4),
        (5, "Física", 1, 101, 17, 5),
        (6, "Fundamentos de Programación", 1, 101, 6, 4),
        (15, "Inglés III", 3, 301, 23, 5),
        (17, "Cálculo Integral", 3, 301, 14, 5),
        (18, "Tópicos de Calidad de Software", 3, 301, 21, 5),
        (19, "Bases de Datos", 3, 301, 20, 5),
        (20, "Programación Orientada a Objetos", 3, 301, 27, 6),
        (21, "Proyecto Integrador I", 3, 301, 25, 4),
        (29, "Inglés V", 5, 501, 12, 5),
        (30, "Liderazgo de Equipos", 5, 501, 8, 4),
        (31, "Ecuaciones Diferenciales", 5, 501, 28, 5),
        (32, "Aplicaciones Web Orientadas a Servicios", 5, 501, 22, 5),
        (33, "Bases de Datos Avanzadas", 5, 501, 20, 5),
        (35, "Proyecto Integrador II", 5, 501, 25, 4),
        (37, "Inglés VI", 7, 701, 7, 5),
        (39, "Formulación de Proyectos de TI", 7, 701, 9, 4),
        (40, "Fundamentos de Inteligencia Artificial", 7, 701, 11, 6),
        (42, "Optativa I", 7, 701, 18, 5),
        (43, "Seguridad Informática", 7, 701, 10, 5),
        (51, "Inglés VIII", 9, 901, 12, 5),
        (52, "Internet de las Cosas", 9, 901, 16, 5),
        (54, "Ciencia de Datos", 9, 901, 31, 6),
        (56, "Optativa III", 9, 901, 18, 5),
        (57, "Proyecto Integrador III", 9, 901, 29, 4),
    ]

    g_students = {g["id"]: g["students"] for g in groups}
    courses = []
    for sid, name, cuat, gid, tid, ws in curriculum:
        courses.append({
            "id": sid * 1000 + gid,
            "code": f"ITIID-{sid}-{cuat}A",
            "name": name,
            "cuatrimestre": cuat,
            "group_id": gid,
            "teacher_id": tid,
            "weekly_sessions": ws,
            "students": g_students[gid],
            "required_room_type": infer_room_type(name),
            "max_sessions_per_day": 2,
        })

    preferences = [
        {"id": "pref_i3_1", "teacher_id": 11, "type": "avoid_late", "hour_start": 15, "hour_end": 16, "weight": 10, "hard": False, "approved": True, "source_text": "Evitar ultimas horas de la noche"},
        {"id": "pref_i3_2", "teacher_id": 31, "type": "avoid_early", "hour_start": 0, "hour_end": 0, "weight": 10, "hard": False, "approved": True, "source_text": "Evitar entrar a las 7:00 am"},
        {"id": "pref_i3_3", "teacher_id": 10, "type": "avoid_day", "day": 4, "weight": 10, "hard": False, "approved": True, "source_text": "No dar clases los viernes"},
        {"id": "pref_i3_4", "teacher_id": 20, "type": "max_daily_hours", "value": 4, "weight": 10, "hard": False, "approved": True, "source_text": "Maximo 4 horas al dia"},
        {"id": "pref_i3_5", "teacher_id": 6, "type": "prefer_consecutive", "weight": 10, "hard": False, "approved": True, "source_text": "Prefiero mis clases seguidas sin huecos"},
    ]

    inst = normalize_instance({
        "metadata": {"instance_id": "I3_itiid_completo", "program": "ITIID"},
        "teachers": teachers,
        "rooms": rooms,
        "groups": groups,
        "courses": courses,
        "preferences": preferences,
    })
    if anonymized:
        inst, _ = anonymize_instance(inst)
    return inst


def get_builtin_instance(instance_key: str, anonymized: bool = False) -> Dict[str, Any]:
    key = instance_key.upper()
    if key == "I1":
        return parse_itc2007_ctt(SAMPLE_ITC2007_CTT, instance_id="I1_itc2007_sample")
    if key == "I2":
        return build_itiid_i2_instance(anonymized=anonymized)
    if key == "I3":
        return build_itiid_i3_instance(anonymized=anonymized)
    if key == "I4":
        inst = build_itiid_i2_instance(anonymized=anonymized)
        inst["metadata"]["instance_id"] = "I4_cambio_docente"
        inst["metadata"]["change_request"] = (
            "El docente Hugo E. Treviño ya no puede los miércoles"
            if not anonymized else "El docente Docente_04 ya no puede los miércoles"
        )
        return inst
    raise ValueError(f"Instancia desconocida: {instance_key}. Usa I1, I2, I3 o I4.")


SAMPLE_ANNOTATED_PREFERENCES: List[Dict[str, Any]] = [
    {"id": "p01", "teacher_id": 1, "text": "Prefiero no dar clases los viernes.", "expected": [{"type": "avoid_day", "day": 4}]},
    {"id": "p02", "teacher_id": 2, "text": "El lunes y miércoles no puedo impartir clases.", "expected": [{"type": "avoid_day", "day": 0}, {"type": "avoid_day", "day": 2}]},
    {"id": "p03", "teacher_id": 3, "text": "Por favor evitar la primera hora a las 7:00.", "expected": [{"type": "avoid_early", "day": None}]},
    {"id": "p04", "teacher_id": 4, "text": "No dar clases muy tarde en la noche.", "expected": [{"type": "avoid_late", "day": None}]},
    {"id": "p05", "teacher_id": 5, "text": "Como máximo 4 horas diarias de clase.", "expected": [{"type": "max_daily_hours", "value": 4}]},
    {"id": "p06", "teacher_id": 6, "text": "Prefiero tener mis clases seguidas sin huecos.", "expected": [{"type": "prefer_consecutive", "day": None}]},
    {"id": "p07", "teacher_id": 7, "text": "Me gustaría dar clases por la mañana.", "expected": [{"type": "prefer_time_range", "day": None, "hour_start": 0, "hour_end": 7}]},
    {"id": "p08", "teacher_id": 8, "text": "No puedo dar clases en la tarde los martes.", "expected": [{"type": "avoid_time_range", "day": 1, "hour_start": 9, "hour_end": 12}]},
    {"id": "p09", "teacher_id": 9, "text": "Prefiero concentrar mis clases el jueves.", "expected": [{"type": "prefer_day", "day": 3}]},
    {"id": "p10", "teacher_id": 10, "text": "No puedo los viernes; máximo 3 clases al día.", "expected": [{"type": "avoid_day", "day": 4}, {"type": "max_daily_hours", "value": 3}]},
    {"id": "p11", "teacher_id": 11, "text": "Prefiero dar clases de 9 a 14 horas.", "expected": [{"type": "prefer_time_range", "day": None, "hour_start": 2, "hour_end": 7}]},
    {"id": "p12", "teacher_id": 12, "text": "Evitar las últimas horas los viernes y además prefiero bloques consecutivos.", "expected": [{"type": "avoid_late", "day": 4}, {"type": "prefer_consecutive", "day": None}]},
]


def generate_kit_comun(root_dir: str) -> Dict[str, str]:
    """Generate the standardized kit_comun/ directory with Excel templates, JSON instances, ITC-2007, and annotated prefs."""
    kit_dir = os.path.join(root_dir, "kit_comun")
    inst_dir = os.path.join(kit_dir, "instancias")
    os.makedirs(inst_dir, exist_ok=True)

    paths: Dict[str, str] = {}

    ctt_path = os.path.join(inst_dir, "I1_itc2007_sample.ctt")
    with open(ctt_path, "w", encoding="utf-8") as fh:
        fh.write(SAMPLE_ITC2007_CTT)
    paths["I1_ctt"] = ctt_path

    for key, fname in [
        ("I1", "I1_itc2007_sample.json"),
        ("I2", "I2_itiid_cuatri7.json"),
        ("I3", "I3_itiid_completo.json"),
        ("I4", "I4_cambio_docente.json"),
    ]:
        data = get_builtin_instance(key, anonymized=False)
        p = os.path.join(inst_dir, fname)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        paths[key] = p

    for key, fname in [("I2", "I2_itiid_cuatri7_anon.json"), ("I3", "I3_itiid_completo_anon.json")]:
        data = get_builtin_instance(key, anonymized=True)
        p = os.path.join(inst_dir, fname)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        paths[f"{key}_anon"] = p

    xlsx_path = os.path.join(kit_dir, "plantilla_itiid.xlsx")
    generate_excel_template(get_builtin_instance("I3", anonymized=False), xlsx_path)
    paths["plantilla_excel"] = xlsx_path

    prefs_path = os.path.join(kit_dir, "preferencias_anotadas.json")
    with open(prefs_path, "w", encoding="utf-8") as fh:
        json.dump(SAMPLE_ANNOTATED_PREFERENCES, fh, ensure_ascii=False, indent=2)
    paths["preferencias_anotadas"] = prefs_path

    return paths
