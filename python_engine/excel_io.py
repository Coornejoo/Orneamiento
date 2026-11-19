"""R1: Excel templates, Excel -> Common JSON importer, and 4-view Excel/PDF exporter.

Exports required by PDF:
1. Sabana general de horario de ITIID
2. Por docente
3. Por grupo
4. Por aula/laboratorio
"""

from __future__ import annotations

import os
from collections import defaultdict
from typing import Any, Dict, List, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .schema import (
    BREAK_HOURS,
    DAYS,
    TIME_SLOTS,
    infer_room_type,
    normalize_instance,
    slot_to_day_hour,
)

# ---------- Excel Styling Helpers ----------
HEADER_FILL = PatternFill("solid", fgColor="1E3A8A")
SUBHEADER_FILL = PatternFill("solid", fgColor="334155")
BREAK_FILL = PatternFill("solid", fgColor="E2E8F0")
CELL_FILL = PatternFill("solid", fgColor="EFF6FF")
ZEBRA_FILL = PatternFill("solid", fgColor="F8FAFC")
THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


def _safe_sheet_title(name: str, existing: set[str]) -> str:
    clean = "".join(ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in str(name)).strip() or "Hoja"
    base = clean[:28]
    candidate = base
    i = 1
    while candidate in existing:
        candidate = f"{base[:25]}_{i}"
        i += 1
    existing.add(candidate)
    return candidate


def _style_grid_sheet(ws: Any, num_cols: int, break_rows: set[int]) -> None:
    for r in range(1, ws.max_row + 1):
        for c in range(1, num_cols + 1):
            cell = ws.cell(row=r, column=c)
            if r == 1:
                cell.font = Font(bold=True, size=13, color="FFFFFF")
                cell.fill = HEADER_FILL
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif r == 2:
                cell.font = Font(bold=True, size=10, color="1E293B")
                cell.alignment = Alignment(horizontal="left", vertical="center")
            elif r == 4:
                cell.font = Font(bold=True, size=10, color="FFFFFF")
                cell.fill = SUBHEADER_FILL
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.border = THIN_BORDER
            elif r >= 5:
                cell.border = THIN_BORDER
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                if r in break_rows:
                    cell.fill = BREAK_FILL
                    cell.font = Font(bold=True, size=9, color="475569")
                elif c == 1:
                    cell.font = Font(bold=True, size=9)
                elif cell.value and str(cell.value).strip() != "-":
                    cell.fill = CELL_FILL
                    cell.font = Font(size=8.5, color="0F172A")
                elif r % 2 == 0:
                    cell.fill = ZEBRA_FILL
    ws.column_dimensions["A"].width = 22
    for c in range(2, num_cols + 1):
        ws.column_dimensions[get_column_letter(c)].width = 24


# ---------- R1: Generate Excel Template from Instance ----------
def generate_excel_template(instance: Dict[str, Any], output_path: str) -> str:
    """Export an instance as the standardized multi-sheet Excel template."""
    inst = normalize_instance(instance)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    meta = inst["metadata"]
    slots_per_day = len(meta["time_slots"])

    df_teachers = pd.DataFrame([
        {
            "id": t["id"],
            "nombre": t["name"],
            "max_horas_dia": t["max_daily_hours"],
        }
        for t in inst["teachers"]
    ])

    df_rooms = pd.DataFrame([
        {
            "id": r["id"],
            "nombre": r["name"],
            "capacidad": r["capacity"],
            "tipo": r["room_type"],
            "equipamiento": ", ".join(r.get("equipment", [])),
        }
        for r in inst["rooms"]
    ])

    df_groups = pd.DataFrame([
        {
            "id": g["id"],
            "nombre": g["name"],
            "cuatrimestre": g["cuatrimestre"],
            "estudiantes": g["students"],
            "max_horas_dia": g["max_daily_hours"],
        }
        for g in inst["groups"]
    ])

    df_courses = pd.DataFrame([
        {
            "id": c["id"],
            "codigo": c["code"],
            "nombre": c["name"],
            "cuatrimestre": c["cuatrimestre"],
            "grupo_id": c["group_id"],
            "docente_id": c["teacher_id"],
            "sesiones_semana": c["weekly_sessions"],
            "estudiantes": c["students"],
            "tipo_aula": c["required_room_type"],
            "max_sesiones_dia": c["max_sessions_per_day"],
        }
        for c in inst["courses"]
    ])

    unavail_rows = []
    shared_rows = []
    for t in inst["teachers"]:
        for s in t["unavailable_slots"]:
            d, h = slot_to_day_hour(s, slots_per_day)
            unavail_rows.append({"recurso_tipo": "docente", "recurso_id": t["id"], "dia": d, "hora": h, "slot": s})
        for s in t["shared_busy_slots"]:
            d, h = slot_to_day_hour(s, slots_per_day)
            shared_rows.append({"recurso_tipo": "docente", "recurso_id": t["id"], "dia": d, "hora": h, "slot": s, "programa_externo": "Otro Programa"})
    for r in inst["rooms"]:
        for s in r["unavailable_slots"]:
            d, h = slot_to_day_hour(s, slots_per_day)
            unavail_rows.append({"recurso_tipo": "aula", "recurso_id": r["id"], "dia": d, "hora": h, "slot": s})
        for s in r["shared_busy_slots"]:
            d, h = slot_to_day_hour(s, slots_per_day)
            shared_rows.append({"recurso_tipo": "aula", "recurso_id": r["id"], "dia": d, "hora": h, "slot": s, "programa_externo": "Otro Programa"})

    df_unavail = pd.DataFrame(unavail_rows or [{"recurso_tipo": "docente", "recurso_id": 1, "dia": 4, "hora": 0, "slot": 68}])
    df_shared = pd.DataFrame(shared_rows or [{"recurso_tipo": "aula", "recurso_id": 1, "dia": 0, "hora": 0, "slot": 0, "programa_externo": "IM"}])

    pref_rows = [
        {
            "id": p["id"],
            "docente_id": p["teacher_id"],
            "tipo": p["type"],
            "dia": p["day"],
            "hora_inicio": p["hour_start"],
            "hora_fin": p["hour_end"],
            "valor": p["value"],
            "peso": p["weight"],
            "dura": p["hard"],
            "aprobada": p["approved"],
            "texto_original": p["source_text"],
        }
        for p in inst["preferences"]
    ]
    df_prefs = pd.DataFrame(pref_rows or [
        {"id": "pref_1", "docente_id": 1, "tipo": "avoid_day", "dia": 4, "hora_inicio": None, "hora_fin": None, "valor": None, "peso": 10, "dura": False, "aprobada": True, "texto_original": "Prefiero no dar clases los viernes"}
    ])

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        df_teachers.to_excel(writer, sheet_name="Docentes", index=False)
        df_rooms.to_excel(writer, sheet_name="Aulas", index=False)
        df_groups.to_excel(writer, sheet_name="Grupos", index=False)
        df_courses.to_excel(writer, sheet_name="Asignaturas", index=False)
        df_unavail.to_excel(writer, sheet_name="NoDisponibilidad", index=False)
        df_shared.to_excel(writer, sheet_name="RecursosCompartidos", index=False)
        df_prefs.to_excel(writer, sheet_name="Preferencias", index=False)

    return output_path


# ---------- R1: Import Excel -> Common JSON with Validation ----------
def import_excel_to_instance(excel_path: str) -> Tuple[Dict[str, Any], List[str]]:
    """Read Excel template, check missing/invalid fields, and return (instance_json, warnings)."""
    warnings: List[str] = []
    xl = pd.ExcelFile(excel_path)
    required_sheets = ["Docentes", "Aulas", "Grupos", "Asignaturas"]
    missing = [s for s in required_sheets if s not in xl.sheet_names]
    if missing:
        raise ValueError(f"Hojas obligatorias faltantes en Excel: {', '.join(missing)}")

    slots_per_day = len(TIME_SLOTS)

    # Docentes
    df_t = xl.parse("Docentes").dropna(how="all")
    teachers = []
    teacher_ids = set()
    for idx, row in df_t.iterrows():
        if pd.isna(row.get("id")) or pd.isna(row.get("nombre")):
            warnings.append(f"Docentes fila {idx + 2}: id o nombre faltante (omitida).")
            continue
        tid = int(row["id"])
        teacher_ids.add(tid)
        teachers.append({
            "id": tid,
            "name": str(row["nombre"]).strip(),
            "max_daily_hours": int(row["max_horas_dia"]) if pd.notna(row.get("max_horas_dia")) else 8,
            "unavailable_slots": [],
            "shared_busy_slots": [],
        })

    # Aulas
    df_r = xl.parse("Aulas").dropna(how="all")
    rooms = []
    for idx, row in df_r.iterrows():
        if pd.isna(row.get("id")) or pd.isna(row.get("nombre")):
            warnings.append(f"Aulas fila {idx + 2}: id o nombre faltante (omitida).")
            continue
        equip = [e.strip() for e in str(row.get("equipamiento", "")).split(",") if e.strip() and e.strip().lower() != "nan"]
        rooms.append({
            "id": int(row["id"]),
            "name": str(row["nombre"]).strip(),
            "capacity": int(row["capacidad"]) if pd.notna(row.get("capacidad")) else 35,
            "room_type": str(row.get("tipo", "aula")).strip().lower(),
            "equipment": equip,
            "unavailable_slots": [],
            "shared_busy_slots": [],
        })

    # Grupos
    df_g = xl.parse("Grupos").dropna(how="all")
    groups = []
    group_ids = set()
    for idx, row in df_g.iterrows():
        if pd.isna(row.get("id")) or pd.isna(row.get("nombre")):
            warnings.append(f"Grupos fila {idx + 2}: id o nombre faltante (omitida).")
            continue
        gid = int(row["id"])
        group_ids.add(gid)
        groups.append({
            "id": gid,
            "name": str(row["nombre"]).strip(),
            "cuatrimestre": int(row["cuatrimestre"]) if pd.notna(row.get("cuatrimestre")) else 1,
            "students": int(row["estudiantes"]) if pd.notna(row.get("estudiantes")) else 30,
            "max_daily_hours": int(row["max_horas_dia"]) if pd.notna(row.get("max_horas_dia")) else 7,
        })

    # Asignaturas
    df_c = xl.parse("Asignaturas").dropna(how="all")
    courses = []
    for idx, row in df_c.iterrows():
        if pd.isna(row.get("id")) or pd.isna(row.get("nombre")):
            warnings.append(f"Asignaturas fila {idx + 2}: id o nombre faltante (omitida).")
            continue
        tid = int(row["docente_id"]) if pd.notna(row.get("docente_id")) else 0
        gid = int(row["grupo_id"]) if pd.notna(row.get("grupo_id")) else 0
        if tid not in teacher_ids:
            warnings.append(f"Asignaturas fila {idx + 2} ({row['nombre']}): docente_id {tid} no existe en Docentes.")
        if gid not in group_ids:
            warnings.append(f"Asignaturas fila {idx + 2} ({row['nombre']}): grupo_id {gid} no existe en Grupos.")
        cname = str(row["nombre"]).strip()
        rtype = str(row.get("tipo_aula")).strip().lower() if pd.notna(row.get("tipo_aula")) else infer_room_type(cname)
        courses.append({
            "id": int(row["id"]),
            "code": str(row["codigo"]).strip() if pd.notna(row.get("codigo")) else f"C-{int(row['id'])}",
            "name": cname,
            "cuatrimestre": int(row["cuatrimestre"]) if pd.notna(row.get("cuatrimestre")) else 1,
            "group_id": gid,
            "teacher_id": tid,
            "weekly_sessions": int(row["sesiones_semana"]) if pd.notna(row.get("sesiones_semana")) else 4,
            "students": int(row["estudiantes"]) if pd.notna(row.get("estudiantes")) else 30,
            "required_room_type": rtype,
            "max_sessions_per_day": int(row["max_sesiones_dia"]) if pd.notna(row.get("max_sesiones_dia")) else 2,
        })

    t_map = {t["id"]: t for t in teachers}
    r_map = {r["id"]: r for r in rooms}

    def _parse_slot_sheet(sheet_name: str, target_field: str) -> None:
        if sheet_name not in xl.sheet_names:
            return
        df = xl.parse(sheet_name).dropna(how="all")
        for _, row in df.iterrows():
            rtype = str(row.get("recurso_tipo", "")).strip().lower()
            rid = int(row["recurso_id"]) if pd.notna(row.get("recurso_id")) else None
            if rid is None:
                continue
            if pd.notna(row.get("slot")):
                slot = int(row["slot"])
            elif pd.notna(row.get("dia")) and pd.notna(row.get("hora")):
                slot = int(row["dia"]) * slots_per_day + int(row["hora"])
            else:
                continue
            if rtype == "docente" and rid in t_map:
                t_map[rid][target_field].append(slot)
            elif rtype == "aula" and rid in r_map:
                r_map[rid][target_field].append(slot)

    _parse_slot_sheet("NoDisponibilidad", "unavailable_slots")
    _parse_slot_sheet("RecursosCompartidos", "shared_busy_slots")

    # Preferencias
    preferences = []
    if "Preferencias" in xl.sheet_names:
        df_p = xl.parse("Preferencias").dropna(how="all")
        for idx, row in df_p.iterrows():
            if pd.isna(row.get("tipo")):
                continue
            preferences.append({
                "id": str(row["id"]) if pd.notna(row.get("id")) else f"pref_{idx + 1}",
                "teacher_id": int(row["docente_id"]) if pd.notna(row.get("docente_id")) else None,
                "type": str(row["tipo"]).strip(),
                "day": int(row["dia"]) if pd.notna(row.get("dia")) else None,
                "hour_start": int(row["hora_inicio"]) if pd.notna(row.get("hora_inicio")) else None,
                "hour_end": int(row["hora_fin"]) if pd.notna(row.get("hora_fin")) else None,
                "value": int(row["valor"]) if pd.notna(row.get("valor")) else None,
                "weight": int(row["peso"]) if pd.notna(row.get("peso")) else 10,
                "hard": bool(row["dura"]) if pd.notna(row.get("dura")) else False,
                "approved": bool(row["aprobada"]) if pd.notna(row.get("aprobada")) else True,
                "source_text": str(row["texto_original"]) if pd.notna(row.get("texto_original")) else "",
            })

    inst = normalize_instance({
        "metadata": {
            "instance_id": os.path.splitext(os.path.basename(excel_path))[0],
            "program": "ITIID",
        },
        "teachers": teachers,
        "rooms": rooms,
        "groups": groups,
        "courses": courses,
        "preferences": preferences,
    })
    return inst, warnings


# ---------- View Builders (4 views: sabana, docente, grupo, aula) ----------
def _index_schedule(instance: Dict[str, Any], assignments: List[Dict[str, Any]]) -> Dict[str, Any]:
    inst = normalize_instance(instance)
    teachers = {t["id"]: t for t in inst["teachers"]}
    rooms = {r["id"]: r for r in inst["rooms"]}
    groups = {g["id"]: g for g in inst["groups"]}
    courses = {c["id"]: c for c in inst["courses"]}
    meta = inst["metadata"]
    slots_per_day = len(meta["time_slots"])

    by_group = defaultdict(lambda: defaultdict(list))
    by_teacher = defaultdict(lambda: defaultdict(list))
    by_room = defaultdict(lambda: defaultdict(list))
    sabana_rows: List[List[str]] = []

    for a in sorted(assignments, key=lambda x: (int(x.get("slot", x.get("start_slot", 0))), int(x.get("group_id", 0)))):
        cid = int(a["course_id"])
        rid = int(a["room_id"])
        slot = int(a.get("slot", a.get("start_slot", 0)))
        course = courses.get(cid, {"name": f"Curso {cid}", "group_id": a.get("group_id", 0), "teacher_id": a.get("teacher_id", 0), "cuatrimestre": "-"})
        gid = int(a.get("group_id", course["group_id"]))
        tid = int(a.get("teacher_id", course["teacher_id"]))
        day, hour = slot_to_day_hour(slot, slots_per_day)

        tname = teachers.get(tid, {}).get("name", f"Docente {tid}")
        rname = rooms.get(rid, {}).get("name", f"Aula {rid}")
        gname = groups.get(gid, {}).get("name", f"Grupo {gid}")
        cname = course["name"]

        by_group[gid][(day, hour)].append(f"{cname}\n{tname}\n[{rname}]")
        by_teacher[tid][(day, hour)].append(f"{cname}\nGrupo {gname}\n[{rname}]")
        by_room[rid][(day, hour)].append(f"{cname}\nGrupo {gname}\n{tname}")

        sabana_rows.append([
            meta["days"][day] if day < len(meta["days"]) else str(day),
            meta["time_slots"][hour] if hour < len(meta["time_slots"]) else str(hour),
            str(course.get("cuatrimestre", "-")),
            gname,
            cname,
            tname,
            rname,
        ])

    return {
        "inst": inst,
        "by_group": by_group,
        "by_teacher": by_teacher,
        "by_room": by_room,
        "sabana_rows": sabana_rows,
    }


def export_schedule_excel(
    instance: Dict[str, Any],
    assignments: List[Dict[str, Any]],
    output_path: str,
    view: str = "all",  # "all" | "sabana" | "grupo" | "docente" | "aula"
) -> str:
    """Export Excel workbook for sabana general, docente, grupo, aula, or all combined."""
    idx = _index_schedule(instance, assignments)
    inst = idx["inst"]
    meta = inst["metadata"]
    days = meta["days"]
    time_slots = meta["time_slots"]
    break_hours = set(meta["break_hours"])

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    used_names: set[str] = set()

    def _add_sabana() -> None:
        ws = wb.create_sheet(_safe_sheet_title("Sabana_General_ITIID", used_names))
        ws.append(["SABANA GENERAL DE HORARIOS - ITIID"])
        ws.merge_cells("A1:G1")
        ws.append([f"Instancia: {meta['instance_id']} | Total sesiones: {len(assignments)}"])
        ws.append([])
        ws.append(["Dia", "Horario", "Cuatri", "Grupo", "Asignatura", "Docente", "Aula / Lab"])
        for row in idx["sabana_rows"]:
            ws.append(row)
        _style_grid_sheet(ws, 7, set())
        ws.column_dimensions["A"].width = 14
        ws.column_dimensions["B"].width = 18
        ws.column_dimensions["C"].width = 8
        ws.column_dimensions["D"].width = 12
        ws.column_dimensions["E"].width = 34
        ws.column_dimensions["F"].width = 24
        ws.column_dimensions["G"].width = 16

    def _add_entity_sheets(prefix: str, entities: List[Dict[str, Any]], grid_map: Any) -> None:
        for ent in entities:
            eid = ent["id"]
            if not grid_map.get(eid):
                continue
            ws = wb.create_sheet(_safe_sheet_title(f"{prefix}_{ent['name']}", used_names))
            ws.append([f"HORARIO ITIID - {prefix.upper()}: {ent['name']}"])
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(days) + 1)
            ws.append([f"Instancia: {meta['instance_id']}"])
            ws.append([])
            ws.append(["Hora", *days])
            break_rows = set()
            for h_idx, h_label in enumerate(time_slots):
                row_num = 5 + h_idx
                if h_idx in break_hours:
                    break_rows.add(row_num)
                    ws.append([h_label, *(["RECESO"] * len(days))])
                else:
                    row = [h_label]
                    for d_idx in range(len(days)):
                        items = grid_map[eid].get((d_idx, h_idx), [])
                        row.append("\n---\n".join(items) if items else "-")
                    ws.append(row)
            _style_grid_sheet(ws, len(days) + 1, break_rows)

    if view in ("all", "sabana"):
        _add_sabana()
    if view in ("all", "grupo"):
        _add_entity_sheets("Grupo", inst["groups"], idx["by_group"])
    if view in ("all", "docente"):
        _add_entity_sheets("Docente", inst["teachers"], idx["by_teacher"])
    if view in ("all", "aula"):
        _add_entity_sheets("Aula", inst["rooms"], idx["by_room"])

    if not wb.sheetnames:
        ws = wb.create_sheet("Vacio")
        ws.append(["Sin asignaciones para exportar"])

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    wb.save(output_path)
    return output_path


def export_schedule_pdf(
    instance: Dict[str, Any],
    assignments: List[Dict[str, Any]],
    output_path: str,
    view: str = "all",  # "all" | "sabana" | "grupo" | "docente" | "aula"
) -> str:
    """Export landscape A4 PDF for sabana general, docente, grupo, aula, or all."""
    idx = _index_schedule(instance, assignments)
    inst = idx["inst"]
    meta = inst["metadata"]
    days = meta["days"]
    time_slots = meta["time_slots"]
    break_hours = set(meta["break_hours"])

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    doc = SimpleDocTemplate(
        output_path,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("T", parent=styles["Heading2"], alignment=1, textColor=colors.HexColor("#1E3A8A"))
    cell_style = ParagraphStyle("C", parent=styles["Normal"], fontSize=6.8, leading=8.2, alignment=1)
    story: List[Any] = []

    def _add_table_page(title: str, headers: List[str], rows: List[List[str]], col_widths: List[float], break_row_indices: set[int]) -> None:
        if story:
            story.append(PageBreak())
        story.append(Paragraph(title, title_style))
        story.append(Spacer(1, 3 * mm))

        data = [headers] + [
            [Paragraph(str(val).replace("\n", "<br/>"), cell_style) for val in r]
            for r in rows
        ]
        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        ts = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ]
        for br in break_row_indices:
            ts.append(("BACKGROUND", (0, br), (-1, br), colors.HexColor("#E2E8F0")))
        tbl.setStyle(TableStyle(ts))
        story.append(tbl)

    if view in ("all", "sabana"):
        _add_table_page(
            f"SABANA GENERAL DE HORARIOS ITIID ({meta['instance_id']})",
            ["Dia", "Horario", "Cuatri", "Grupo", "Asignatura", "Docente", "Aula / Lab"],
            idx["sabana_rows"] or [["-", "-", "-", "-", "Sin asignaciones", "-", "-"]],
            [24 * mm, 32 * mm, 14 * mm, 22 * mm, 78 * mm, 62 * mm, 38 * mm],
            set(),
        )

    def _add_entity_pages(label: str, entities: List[Dict[str, Any]], grid_map: Any) -> None:
        w_hour = 34 * mm
        w_day = (277 * mm - w_hour) / max(1, len(days))
        for ent in entities:
            eid = ent["id"]
            if not grid_map.get(eid):
                continue
            rows = []
            breaks = set()
            for h_idx, h_label in enumerate(time_slots):
                if h_idx in break_hours:
                    breaks.add(h_idx + 1)
                    rows.append([h_label, *(["RECESO"] * len(days))])
                else:
                    row = [h_label]
                    for d_idx in range(len(days)):
                        items = grid_map[eid].get((d_idx, h_idx), [])
                        row.append("\n".join(items) if items else "-")
                    rows.append(row)
            _add_table_page(
                f"HORARIO ITIID - {label}: {ent['name']}",
                ["Hora", *days],
                rows,
                [w_hour, *([w_day] * len(days))],
                breaks,
            )

    if view in ("all", "grupo"):
        _add_entity_pages("GRUPO", inst["groups"], idx["by_group"])
    if view in ("all", "docente"):
        _add_entity_pages("DOCENTE", inst["teachers"], idx["by_teacher"])
    if view in ("all", "aula"):
        _add_entity_pages("AULA / LAB", inst["rooms"], idx["by_room"])

    if not story:
        story.append(Paragraph("Sin asignaciones para exportar.", styles["Normal"]))

    doc.build(story)
    return output_path
