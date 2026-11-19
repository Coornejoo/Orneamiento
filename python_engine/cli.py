"""CLI & JSON-RPC entry point for python_engine (standalone Python CLI + Node.js bridge).

Examples:
  python -m python_engine.cli init-kit
  python -m python_engine.cli solve --instance I2 --method cpsat --scenario C --export-dir exports/
  python -m python_engine.cli benchmark --instance I2 --ga-runs 10 --time-limit 5
  python -m python_engine.cli eval-r5
  python -m python_engine.cli rpc   (reads JSON command from stdin, outputs JSON to stdout)
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import tempfile
from typing import Any, Dict

from .benchmark import run_benchmark
from .excel_io import export_schedule_excel, export_schedule_pdf, import_excel_to_instance
from .instances import (
    SAMPLE_ANNOTATED_PREFERENCES,
    generate_kit_comun,
    get_builtin_instance,
    parse_itc2007_ctt,
)
from .llm.explainer import apply_change_and_reschedule, explain_conflicts, solve_llm_direct
from .llm.extractor import evaluate_extraction_f1, extract_preferences
from .schema import anonymize_instance, from_react_payload, normalize_instance
from .solvers.cpp_bridge import solve_cpp_legacy
from .solvers.cpsat_solver import solve_cpsat
from .solvers.ga_solver import solve_ga, solve_ga_multirun
from .solvers.local_search import solve_backtracking_mrv, solve_hill_climbing
from .validator import validate_schedule


def _project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_instance_arg(instance_arg: str, anonymized: bool = False) -> Dict[str, Any]:
    up = instance_arg.upper()
    if up in ("I1", "I2", "I3", "I4"):
        return get_builtin_instance(up, anonymized=anonymized)
    if instance_arg.lower().endswith(".xlsx"):
        inst, _ = import_excel_to_instance(instance_arg)
    elif instance_arg.lower().endswith(".ctt"):
        with open(instance_arg, "r", encoding="utf-8") as fh:
            inst = parse_itc2007_ctt(fh.read(), instance_id=os.path.splitext(os.path.basename(instance_arg))[0])
    else:
        with open(instance_arg, "r", encoding="utf-8") as fh:
            inst = normalize_instance(json.load(fh))
    if anonymized:
        inst, _ = anonymize_instance(inst)
    return inst


def _dispatch_solve(
    instance: Dict[str, Any],
    method: str = "cpsat",
    scenario: str = "C",
    time_limit: float = 10.0,
    ga_runs: int = 1,
    baseline_assignments: Any = None,
    llm_config: Any = None,
) -> Dict[str, Any]:
    m = method.lower()
    if m == "cpsat":
        return solve_cpsat(instance, scenario=scenario, time_limit_seconds=time_limit, baseline_assignments=baseline_assignments)
    if m in ("ga", "genetic", "genetic_algorithm"):
        if ga_runs > 1:
            return solve_ga_multirun(instance, scenario=scenario, runs=ga_runs, time_limit_per_run=max(0.6, time_limit / min(ga_runs, 4)), baseline_assignments=baseline_assignments)
        return solve_ga(instance, scenario=scenario, time_limit_seconds=time_limit, baseline_assignments=baseline_assignments)
    if m in ("hill_climbing", "hc", "local_search"):
        return solve_hill_climbing(instance, scenario=scenario, time_limit_seconds=time_limit, baseline_assignments=baseline_assignments)
    if m in ("backtracking_mrv", "mrv"):
        return solve_backtracking_mrv(instance, scenario=scenario, time_limit_seconds=time_limit, baseline_assignments=baseline_assignments)
    if m in ("cpp", "cpp_legacy", "cpp_backtracking_legacy"):
        return solve_cpp_legacy(instance, scenario=scenario, time_limit_seconds=time_limit, baseline_assignments=baseline_assignments)
    if m == "llm_direct":
        return solve_llm_direct(instance, scenario=scenario, with_validator_feedback=False, llm_config=llm_config)
    if m == "llm_direct_feedback":
        return solve_llm_direct(instance, scenario=scenario, with_validator_feedback=True, feedback_rounds=2, llm_config=llm_config)
    raise ValueError(f"Metodo desconocido: {method}")


def handle_rpc(req: Dict[str, Any]) -> Dict[str, Any]:
    """Process a single JSON RPC command from Node.js server."""
    action = str(req.get("action", "")).lower()

    if action == "solve":
        raw_inst = req.get("instance")
        if raw_inst:
            inst = from_react_payload(raw_inst)
        else:
            inst = get_builtin_instance(req.get("instance_key", "I2"), anonymized=bool(req.get("anonymized", False)))
        res = _dispatch_solve(
            inst,
            method=req.get("method", "cpsat"),
            scenario=req.get("scenario", "C"),
            time_limit=float(req.get("time_limit", 10.0)),
            ga_runs=int(req.get("ga_runs", 1)),
            baseline_assignments=req.get("baseline_assignments"),
            llm_config=req.get("llm_config"),
        )
        res["instance"] = inst
        return res

    if action == "validate":
        inst = from_react_payload(req["instance"])
        assignments = req.get("assignments", [])
        scenario = req.get("scenario", "C")
        baseline = req.get("baseline_assignments")
        return validate_schedule(inst, assignments, scenario=scenario, baseline_assignments=baseline)

    if action == "benchmark":
        if req.get("instance"):
            inst = from_react_payload(req["instance"])
        else:
            inst = get_builtin_instance(req.get("instance_key", "I2"), anonymized=bool(req.get("anonymized", False)))
        return run_benchmark(
            inst,
            scenario=req.get("scenario", "C"),
            time_limit_seconds=float(req.get("time_limit", 5.0)),
            ga_runs=int(req.get("ga_runs", 10)),
            include_cpp=bool(req.get("include_cpp", True)),
            include_scenarios_abc=bool(req.get("include_scenarios_abc", True)),
            llm_config=req.get("llm_config"),
        )

    if action == "get_instance":
        key = req.get("instance_key", "I2")
        anon = bool(req.get("anonymized", False))
        return {"instance": get_builtin_instance(key, anonymized=anon)}

    if action == "import_excel":
        b64 = req.get("file_base64", "")
        if not b64:
            return {"error": "file_base64 requerido"}
        raw_bytes = base64.b64decode(b64)
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
            tf.write(raw_bytes)
            tmp_path = tf.name
        try:
            inst, warnings = import_excel_to_instance(tmp_path)
            return {"instance": inst, "warnings": warnings}
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    if action == "export":
        inst = from_react_payload(req["instance"])
        assignments = req.get("assignments", [])
        fmt = str(req.get("format", "xlsx")).lower()
        view = str(req.get("view", "all")).lower()
        suffix = ".pdf" if fmt == "pdf" else ".xlsx"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
            tmp_path = tf.name
        try:
            if fmt == "pdf":
                export_schedule_pdf(inst, assignments, tmp_path, view=view)
            else:
                export_schedule_excel(inst, assignments, tmp_path, view=view)
            with open(tmp_path, "rb") as fh:
                data_b64 = base64.b64encode(fh.read()).decode("ascii")
            return {
                "filename": f"Horario_ITIID_{view}{suffix}",
                "mime": "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "file_base64": data_b64,
            }
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    if action == "llm_extract":
        return extract_preferences(
            text=str(req.get("text", "")),
            teacher_id=req.get("teacher_id"),
            llm_config=req.get("llm_config"),
        )

    if action == "llm_eval_r5":
        dataset = req.get("dataset") or SAMPLE_ANNOTATED_PREFERENCES
        return evaluate_extraction_f1(dataset, llm_config=req.get("llm_config"))

    if action == "llm_explain":
        inst = from_react_payload(req["instance"])
        val = req.get("validation")
        if not val:
            val = validate_schedule(inst, req.get("assignments", []), scenario=req.get("scenario", "C"))
        return explain_conflicts(inst, val, llm_config=req.get("llm_config"))

    if action == "llm_reprogram":
        inst = from_react_payload(req["instance"])
        baseline = req.get("baseline_assignments", [])
        text = str(req.get("request_text", ""))
        return apply_change_and_reschedule(
            inst,
            baseline_assignments=baseline,
            request_text=text,
            scenario=req.get("scenario", "C"),
            time_limit_seconds=float(req.get("time_limit", 12.0)),
            llm_config=req.get("llm_config"),
        )

    if action == "init_kit":
        return {"paths": generate_kit_comun(_project_root())}

    return {"error": f"Accion RPC desconocida: {action}"}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="ITIID Intelligent Timetabling CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-kit", help="Genera kit_comun/ (plantillas Excel, instancias I1-I4, preferencias anotadas)")
    sub.add_parser("rpc", help="Modo puente JSON stdin->stdout para Node.js")

    p_solve = sub.add_parser("solve", help="Resuelve una instancia con un metodo y la valida")
    p_solve.add_argument("--instance", default="I2", help="I1|I2|I3|I4 o ruta a .json/.xlsx/.ctt")
    p_solve.add_argument("--method", default="cpsat", help="cpsat|ga|hill_climbing|backtracking_mrv|cpp|llm_direct|llm_direct_feedback")
    p_solve.add_argument("--scenario", default="C", choices=["A", "B", "C"])
    p_solve.add_argument("--time-limit", type=float, default=10.0)
    p_solve.add_argument("--ga-runs", type=int, default=1)
    p_solve.add_argument("--anonymized", action="store_true")
    p_solve.add_argument("--export-dir", default="", help="Carpeta para exportar Excel y PDF en las 4 vistas")
    p_solve.add_argument("--out-json", default="")

    p_bench = sub.add_parser("benchmark", help="Compara todos los metodos sobre una instancia")
    p_bench.add_argument("--instance", default="I2")
    p_bench.add_argument("--scenario", default="C", choices=["A", "B", "C"])
    p_bench.add_argument("--time-limit", type=float, default=5.0)
    p_bench.add_argument("--ga-runs", type=int, default=10)
    p_bench.add_argument("--scenarios-abc", action="store_true")
    p_bench.add_argument("--out-json", default="")

    p_r5 = sub.add_parser("eval-r5", help="Evalua precision, recall y F1 del extractor de preferencias R5")
    p_r5.add_argument("--dataset", default="", help="Ruta JSON opcional (por defecto kit_comun/preferencias_anotadas.json)")

    p_imp = sub.add_parser("import-excel", help="Valida e importa una plantilla Excel a JSON comun")
    p_imp.add_argument("excel_path")
    p_imp.add_argument("--out-json", default="")

    args = parser.parse_args()

    if args.cmd == "rpc":
        raw = sys.stdin.read()
        req = json.loads(raw) if raw.strip() else {}
        try:
            res = handle_rpc(req)
        except Exception as exc:  # noqa: BLE001
            res = {"error": str(exc)}
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.cmd == "init-kit":
        paths = generate_kit_comun(_project_root())
        print(json.dumps({"ok": True, "paths": paths}, ensure_ascii=False, indent=2))
        return

    if args.cmd == "import-excel":
        inst, warnings = import_excel_to_instance(args.excel_path)
        if args.out_json:
            with open(args.out_json, "w", encoding="utf-8") as fh:
                json.dump(inst, fh, ensure_ascii=False, indent=2)
        print(json.dumps({"ok": True, "warnings": warnings, "summary": {k: len(inst[k]) for k in ("teachers", "rooms", "groups", "courses", "preferences")}}, ensure_ascii=False, indent=2))
        return

    if args.cmd == "eval-r5":
        ds = SAMPLE_ANNOTATED_PREFERENCES
        if args.dataset:
            with open(args.dataset, "r", encoding="utf-8") as fh:
                ds = json.load(fh)
        res = evaluate_extraction_f1(ds)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.cmd == "solve":
        inst = _load_instance_arg(args.instance, anonymized=args.anonymized)
        res = _dispatch_solve(inst, method=args.method, scenario=args.scenario, time_limit=args.time_limit, ga_runs=args.ga_runs)
        if args.export_dir:
            os.makedirs(args.export_dir, exist_ok=True)
            base = f"{inst['metadata']['instance_id']}_{args.method}_{args.scenario}"
            for view in ("all", "sabana", "docente", "grupo", "aula"):
                export_schedule_excel(inst, res["assignments"], os.path.join(args.export_dir, f"{base}_{view}.xlsx"), view=view)
            export_schedule_pdf(inst, res["assignments"], os.path.join(args.export_dir, f"{base}_completo.pdf"), view="all")
        if args.out_json:
            with open(args.out_json, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, indent=2)
        compact = {k: v for k, v in res.items() if k != "assignments"}
        compact["assignments_count"] = len(res["assignments"])
        print(json.dumps(compact, ensure_ascii=False, indent=2))
        return

    if args.cmd == "benchmark":
        inst = _load_instance_arg(args.instance)
        res = run_benchmark(
            inst,
            scenario=args.scenario,
            time_limit_seconds=args.time_limit,
            ga_runs=args.ga_runs,
            include_scenarios_abc=args.scenarios_abc,
        )
        if args.out_json:
            with open(args.out_json, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, indent=2)
        compact = {k: v for k, v in res.items() if k != "best_schedule"}
        print(json.dumps(compact, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
