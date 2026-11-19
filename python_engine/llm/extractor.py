"""R5: LLM preference extractor (Spanish text -> JSON constraints with human review) & F1 evaluator."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from .client import LLMClient

DAY_PATTERNS: List[Tuple[str, int]] = [
    (r"\blunes\b", 0),
    (r"\bmartes\b", 1),
    (r"\bmiercoles\b", 2),
    (r"\bjueves\b", 3),
    (r"\bviernes\b", 4),
]

EXTRACTOR_SYSTEM_PROMPT = """Eres un extractor de restricciones de horarios universitarios (ITIID).
Convierte preferencias docentes escritas en espanol a un objeto JSON con la clave "constraints" (lista).
NO generes ni asignes horarios. Solo traduce el texto a restricciones estructuradas.

Tipos permitidos:
- "avoid_day": requiere "day" (0=Lunes..4=Viernes)
- "prefer_day": requiere "day" (0..4)
- "avoid_time_range": requiere "hour_start" y "hour_end" (indices 0..16), opcional "day"
- "prefer_time_range": requiere "hour_start" y "hour_end" (indices 0..16), opcional "day"
- "avoid_early": evitar primeras horas (7:00-8:50), hour_end=1
- "avoid_late": evitar ultimas horas (18:00-20:45), hour_start=14
- "max_daily_hours": requiere "value" (entero de horas maximas al dia)
- "prefer_consecutive": prefiere clases seguidas sin huecos

Mapa de horas a indices:
0=07:00, 1=07:55, 2=08:50, 3=09:45, 5=11:10, 6=12:05, 7=13:00,
9=14:00, 10=14:55, 11=15:50, 12=16:45, 14=18:00, 15=18:55, 16=19:50.
Manana=0..7, Tarde=9..12, Noche=14..16.

Devuelve estrictamente JSON valido:
{"constraints": [{"type": "...", "day": null, "hour_start": null, "hour_end": null, "value": null, "hard": false, "weight": 10}]}
"""


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def _hour_to_slot_index(hour_24: int) -> int:
    mapping = {
        7: 0, 8: 1, 9: 2, 10: 3, 11: 5, 12: 6, 13: 7,
        14: 9, 15: 10, 16: 11, 17: 12, 18: 14, 19: 15, 20: 16, 21: 16,
    }
    if hour_24 < 7:
        return 0
    return mapping.get(hour_24, 16)


def _rule_based_extract(text: str, teacher_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Deterministic Spanish NLP fallback parser for offline evaluation and testing."""
    norm = _strip_accents(text.lower())
    results: List[Dict[str, Any]] = []

    is_hard = bool(re.search(r"\b(no puedo|imposible|nunca|obligatorio|definitivamente no|ya no puede|no puede)\b", norm))
    weight = 20 if is_hard else 10

    # Split clauses by punctuation / conjunctions to handle multi-preference sentences
    clauses = re.split(r"[.;\n]|(?:\by\s+tambien\b)|(?:\bademas\b)", norm)

    for clause in clauses:
        clause = clause.strip()
        if not clause:
            continue

        days_found = [d_idx for pat, d_idx in DAY_PATTERNS if re.search(pat, clause)]
        negative = bool(re.search(r"\b(no\s+|evitar|sin\s+|libre|descans|ninguna|imposible|tampoco|menos)\b", clause))
        prefer = bool(re.search(r"\b(prefiero|ojala|mejor|gustaria|concentrar|solo|unicamente)\b", clause))

        # 1. Max daily hours
        m_max = re.search(r"(?:maximo|como maximo|no mas de|a lo sumo|limite de)\s+(\d+)\s*(?:horas|clases|sesiones)", clause)
        if m_max:
            results.append({
                "teacher_id": teacher_id,
                "type": "max_daily_hours",
                "day": None,
                "hour_start": None,
                "hour_end": None,
                "value": int(m_max.group(1)),
                "hard": is_hard,
                "weight": weight,
                "approved": False,
                "source_text": text,
            })
            continue

        # 2. Consecutive / no gaps
        if re.search(r"\b(seguid[oa]s|consecutiv[oa]s|sin huecos|horas muertas|junt[oa]s|compacto|en bloque)\b", clause):
            results.append({
                "teacher_id": teacher_id,
                "type": "prefer_consecutive",
                "day": None,
                "hour_start": None,
                "hour_end": None,
                "value": None,
                "hard": False,
                "weight": weight,
                "approved": False,
                "source_text": text,
            })
            continue

        # 3. Avoid early / avoid late
        if re.search(r"\b(primera hora|primeras horas|muy temprano|a las 7|7:00)\b", clause) and negative:
            results.append({
                "teacher_id": teacher_id,
                "type": "avoid_early",
                "day": days_found[0] if len(days_found) == 1 else None,
                "hour_start": 0,
                "hour_end": 1,
                "value": None,
                "hard": is_hard,
                "weight": weight,
                "approved": False,
                "source_text": text,
            })
            continue

        if re.search(r"\b(ultima hora|ultimas horas|muy tarde|en la noche|despues de las 6|despues de las 18|18:00|19:00|20:00)\b", clause) and negative:
            results.append({
                "teacher_id": teacher_id,
                "type": "avoid_late",
                "day": days_found[0] if len(days_found) == 1 else None,
                "hour_start": 14,
                "hour_end": 16,
                "value": None,
                "hard": is_hard,
                "weight": weight,
                "approved": False,
                "source_text": text,
            })
            continue

        # 4. Explicit time range ("de 9 a 14", "entre 14:00 y 18:00", "por la manana", "en la tarde")
        m_range = re.search(r"(?:de|entre)\s+(?:las\s+)?(\d{1,2})(?::\d{2})?\s*(?:a|y|-|hasta)\s*(?:las\s+)?(\d{1,2})(?::\d{2})?", clause)
        m_after = re.search(r"(?:despues de|a partir de)\s+(?:las\s+)?(\d{1,2})(?::\d{2})?", clause)
        m_before = re.search(r"antes de\s+(?:las\s+)?(\d{1,2})(?::\d{2})?", clause)

        h_range: Optional[Tuple[int, int]] = None
        if m_range:
            h1, h2 = int(m_range.group(1)), int(m_range.group(2))
            if h2 <= 8 and h1 >= 1 and h2 < h1:
                h2 += 12
            h_range = (_hour_to_slot_index(h1), _hour_to_slot_index(max(h1, h2 - 1)))
        elif m_after:
            h1 = int(m_after.group(1))
            if h1 <= 8:
                h1 += 12
            h_range = (_hour_to_slot_index(h1), 16)
        elif m_before:
            h2 = int(m_before.group(1))
            h_range = (0, max(0, _hour_to_slot_index(h2) - 1))
        elif re.search(r"\b(manana|matutino)\b", clause):
            h_range = (0, 7)
        elif re.search(r"\b(tarde|vespertino)\b", clause):
            h_range = (9, 12)
        elif re.search(r"\b(noche|nocturno)\b", clause):
            h_range = (14, 16)

        if h_range is not None:
            ctype = "avoid_time_range" if negative else "prefer_time_range"
            target_days = days_found if days_found else [None]
            for d in target_days:
                results.append({
                    "teacher_id": teacher_id,
                    "type": ctype,
                    "day": d,
                    "hour_start": h_range[0],
                    "hour_end": h_range[1],
                    "value": None,
                    "hard": is_hard and negative,
                    "weight": weight,
                    "approved": False,
                    "source_text": text,
                })
            continue

        # 5. Day-only constraints
        if days_found:
            ctype = "avoid_day" if negative else ("prefer_day" if prefer else "avoid_day")
            for d in days_found:
                results.append({
                    "teacher_id": teacher_id,
                    "type": ctype,
                    "day": d,
                    "hour_start": None,
                    "hour_end": None,
                    "value": None,
                    "hard": is_hard and negative,
                    "weight": weight,
                    "approved": False,
                    "source_text": text,
                })

    return results


def _parse_json_from_llm(raw_text: str) -> Optional[Dict[str, Any]]:
    raw = raw_text.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


def extract_preferences(
    text: str,
    teacher_id: Optional[int] = None,
    llm_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Extract structured JSON constraints from Spanish preference text.

    Always sets approved=False so a human coordinator reviews before adding to the solver.
    """
    client = LLMClient(llm_config)
    resp = client.complete(
        EXTRACTOR_SYSTEM_PROMPT,
        f"Texto del docente (teacher_id={teacher_id}):\n\"{text}\"",
        json_mode=True,
    )

    constraints: List[Dict[str, Any]] = []
    provider_used = resp["provider_used"]

    if resp["ok"]:
        parsed = _parse_json_from_llm(resp["text"])
        if parsed and isinstance(parsed.get("constraints"), list):
            for idx, c in enumerate(parsed["constraints"]):
                if not isinstance(c, dict) or not c.get("type"):
                    continue
                constraints.append({
                    "id": f"ext_{teacher_id or 0}_{idx + 1}",
                    "teacher_id": teacher_id,
                    "type": str(c["type"]),
                    "day": int(c["day"]) if c.get("day") is not None else None,
                    "hour_start": int(c["hour_start"]) if c.get("hour_start") is not None else None,
                    "hour_end": int(c["hour_end"]) if c.get("hour_end") is not None else None,
                    "value": int(c["value"]) if c.get("value") is not None else None,
                    "hard": bool(c.get("hard", False)),
                    "weight": int(c.get("weight", 10)),
                    "approved": False,  # Requires human review!
                    "source_text": text,
                })

    if not constraints:
        # Use deterministic fallback
        raw_fb = _rule_based_extract(text, teacher_id=teacher_id)
        for idx, c in enumerate(raw_fb):
            c["id"] = f"ext_{teacher_id or 0}_{idx + 1}"
            constraints.append(c)
        if resp["ok"]:
            provider_used += "+fallback"

    return {
        "source_text": text,
        "teacher_id": teacher_id,
        "provider_used": provider_used,
        "requires_human_review": True,
        "constraints": constraints,
        "error": resp.get("error"),
    }


def _constraint_signature(c: Dict[str, Any]) -> Tuple[Any, ...]:
    """Canonical comparable key for Precision/Recall/F1 evaluation."""
    ctype = str(c.get("type", ""))
    day = c.get("day")
    if ctype in ("avoid_day", "prefer_day"):
        return (ctype, day)
    if ctype == "max_daily_hours":
        return (ctype, c.get("value"))
    if ctype in ("avoid_early", "avoid_late", "prefer_consecutive"):
        return (ctype, day)
    if ctype in ("avoid_time_range", "prefer_time_range"):
        # Allow +/- 1 slot tolerance bucket by rounding to 2-slot window or exact match
        return (ctype, day, c.get("hour_start"), c.get("hour_end"))
    return (ctype, day, c.get("value"))


def _prf(tp: int, fp: int, fn: int) -> Dict[str, Any]:
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
    }


def evaluate_extraction_f1(
    annotated_dataset: List[Dict[str, Any]],
    llm_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate R5 extractor with Precision, Recall, and F1 overall and per constraint type (P2)."""
    tp_total = fp_total = fn_total = 0
    by_type: Dict[str, Dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    details: List[Dict[str, Any]] = []
    providers = set()

    for sample in annotated_dataset:
        text = sample["text"]
        tid = sample.get("teacher_id")
        gold = sample.get("expected", [])
        res = extract_preferences(text, teacher_id=tid, llm_config=llm_config)
        pred = res["constraints"]
        providers.add(res["provider_used"])

        gold_sigs = {_constraint_signature(c) for c in gold}
        pred_sigs = {_constraint_signature(c) for c in pred}

        matched = gold_sigs & pred_sigs
        false_pos = pred_sigs - gold_sigs
        false_neg = gold_sigs - pred_sigs

        tp_total += len(matched)
        fp_total += len(false_pos)
        fn_total += len(false_neg)

        for sig in matched:
            by_type[sig[0]]["tp"] += 1
        for sig in false_pos:
            by_type[sig[0]]["fp"] += 1
        for sig in false_neg:
            by_type[sig[0]]["fn"] += 1

        details.append({
            "id": sample.get("id"),
            "text": text,
            "expected_count": len(gold),
            "predicted_count": len(pred),
            "exact_match": gold_sigs == pred_sigs,
            "predicted": pred,
            "expected": gold,
        })

    per_type_metrics = {
        ctype: _prf(cnt["tp"], cnt["fp"], cnt["fn"])
        for ctype, cnt in sorted(by_type.items())
    }
    macro_f1 = (
        round(sum(m["f1"] for m in per_type_metrics.values()) / len(per_type_metrics), 4)
        if per_type_metrics else 0.0
    )

    return {
        "samples_evaluated": len(annotated_dataset),
        "providers_used": sorted(providers),
        "overall_micro": _prf(tp_total, fp_total, fn_total),
        "macro_f1": macro_f1,
        "by_constraint_type": per_type_metrics,
        "details": details,
    }
