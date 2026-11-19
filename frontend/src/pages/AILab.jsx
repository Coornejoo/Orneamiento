import React, { useState } from 'react';
import { storage } from '../utils/storage';
import {
    Play, Loader, Trophy, MessageSquare, RefreshCw, CheckCircle2,
    XCircle, Sparkles, ShieldAlert, BarChart3, Check
} from 'lucide-react';
import {
    ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, Legend, CartesianGrid
} from 'recharts';

const API = 'http://localhost:3001';

const AILab = () => {
    const [tab, setTab] = useState('benchmark'); // 'benchmark' | 'extractor' | 'explainer'
    const [llmProvider, setLlmProvider] = useState('offline');

    // Tab 1: Benchmark
    const [benchInstance, setBenchInstance] = useState('I2');
    const [benchScenario, setBenchScenario] = useState('C');
    const [benchTime, setBenchTime] = useState(4);
    const [benchGaRuns, setBenchGaRuns] = useState(10);
    const [benchLoading, setBenchLoading] = useState(false);
    const [benchResult, setBenchResult] = useState(null);
    const [benchError, setBenchError] = useState(null);

    // Tab 2: R5 Extractor
    const [prefText, setPrefText] = useState('Prefiero no dar clases los viernes; máximo 4 horas diarias y clases seguidas sin huecos.');
    const [prefTeacherId, setPrefTeacherId] = useState(11);
    const [extractLoading, setExtractLoading] = useState(false);
    const [extracted, setExtracted] = useState([]);
    const [extractProvider, setExtractProvider] = useState('');
    const [savedPrefs, setSavedPrefs] = useState(() => storage.getAIPreferences());
    const [r5EvalLoading, setR5EvalLoading] = useState(false);
    const [r5Eval, setR5Eval] = useState(null);

    // Tab 3: R6 Explainer & I4 Rescheduling
    const [explainLoading, setExplainLoading] = useState(false);
    const [explanation, setExplanation] = useState(null);
    const [changeRequest, setChangeRequest] = useState('El docente Hugo E. Treviño ya no puede los miércoles');
    const [reprogLoading, setReprogLoading] = useState(false);
    const [reprogResult, setReprogResult] = useState(null);
    const [reprogError, setReprogError] = useState(null);

    const runBenchmark = async () => {
        setBenchLoading(true);
        setBenchError(null);
        try {
            const resp = await fetch(`${API}/api/py/benchmark`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    instance_key: benchInstance,
                    scenario: benchScenario,
                    time_limit: Number(benchTime),
                    ga_runs: Number(benchGaRuns),
                    include_scenarios_abc: true,
                    llm_config: { provider: llmProvider },
                }),
            });
            const data = await resp.json();
            if (data.error) throw new Error(data.error);
            setBenchResult(data);
        } catch (err) {
            setBenchError(err.message);
        } finally {
            setBenchLoading(false);
        }
    };

    const runExtract = async () => {
        setExtractLoading(true);
        try {
            const resp = await fetch(`${API}/api/py/llm/extract`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: prefText,
                    teacher_id: Number(prefTeacherId),
                    llm_config: { provider: llmProvider },
                }),
            });
            const data = await resp.json();
            setExtracted(data.constraints || []);
            setExtractProvider(data.provider_used || '');
        } finally {
            setExtractLoading(false);
        }
    };

    const approveConstraint = (item) => {
        const approved = { ...item, approved: true, id: `${item.id}_${Date.now()}` };
        const next = [...savedPrefs, approved];
        setSavedPrefs(next);
        storage.setAIPreferences(next);
        setExtracted((prev) => prev.filter((x) => x !== item));
    };

    const removeSavedPref = (id) => {
        const next = savedPrefs.filter((p) => p.id !== id);
        setSavedPrefs(next);
        storage.setAIPreferences(next);
    };

    const runEvalR5 = async () => {
        setR5EvalLoading(true);
        try {
            const resp = await fetch(`${API}/api/py/llm/eval-r5`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ llm_config: { provider: llmProvider } }),
            });
            setR5Eval(await resp.json());
        } finally {
            setR5EvalLoading(false);
        }
    };

    const runExplainCurrent = async () => {
        setExplainLoading(true);
        setReprogError(null);
        try {
            const aiInst = storage.getAIInstance();
            const sched = storage.getSchedule();
            const val = storage.getAIValidation();
            if (!aiInst || !sched) {
                throw new Error('Primero genera un horario en la sección "Horarios" (o usa Reprogramación I4 abajo).');
            }
            const resp = await fetch(`${API}/api/py/llm/explain`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    instance: aiInst,
                    assignments: sched,
                    validation: val,
                    llm_config: { provider: llmProvider },
                }),
            });
            const data = await resp.json();
            if (data.error) throw new Error(data.error);
            setExplanation(data);
        } catch (err) {
            setReprogError(err.message);
        } finally {
            setExplainLoading(false);
        }
    };

    const runReprogramI4 = async () => {
        setReprogLoading(true);
        setReprogError(null);
        try {
            let inst = storage.getAIInstance();
            let baseline = storage.getSchedule();
            // If no active AI schedule yet, auto-solve I2 with CP-SAT as baseline
            if (!inst || !baseline || baseline.length === 0) {
                const initResp = await fetch(`${API}/api/py/solve`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ instance_key: 'I2', method: 'cpsat', scenario: 'C', time_limit: 8 }),
                });
                const initData = await initResp.json();
                if (initData.error) throw new Error(initData.error);
                inst = initData.instance;
                baseline = initData.assignments;
                storage.setAIInstance(inst);
                storage.setSchedule(baseline);
                storage.setAIValidation(initData.validation);
            }

            const resp = await fetch(`${API}/api/py/llm/reprogram`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    instance: inst,
                    baseline_assignments: baseline,
                    request_text: changeRequest,
                    scenario: 'C',
                    time_limit: 10,
                    llm_config: { provider: llmProvider },
                }),
            });
            const data = await resp.json();
            if (data.error || !data.ok) throw new Error(data.error || 'No se pudo reprogramar');
            setReprogResult(data);
            if (data.reschedule_result?.assignments?.length) {
                storage.setAIInstance(data.updated_instance);
                storage.setSchedule(data.reschedule_result.assignments);
                storage.setAIValidation(data.reschedule_result.validation);
            }
        } catch (err) {
            setReprogError(err.message);
        } finally {
            setReprogLoading(false);
        }
    };

    return (
        <div className="p-8 space-y-6">
            <div className="flex flex-wrap justify-between items-center gap-4">
                <div>
                    <h2 className="text-2xl font-bold text-gray-800">Laboratorio de IA y Comparativa (ITIID)</h2>
                    <p className="text-sm text-gray-500">
                        Regla de diseño: el motor optimiza y el validador decide; el LLM solo traduce preferencias, explica conflictos y propone ajustes.
                    </p>
                </div>
                <div className="flex items-center gap-2 bg-white px-3 py-2 rounded-lg border">
                    <span className="text-xs font-medium text-gray-600">Proveedor LLM:</span>
                    <select
                        value={llmProvider}
                        onChange={(e) => setLlmProvider(e.target.value)}
                        className="text-sm border rounded px-2 py-1"
                    >
                        <option value="offline">Simulado / Offline</option>
                        <option value="ollama">Ollama (Local)</option>
                        <option value="openai">OpenAI API (.env)</option>
                        <option value="gemini">Gemini API (.env)</option>
                    </select>
                </div>
            </div>

            {/* Tabs */}
            <div className="flex gap-2 border-b">
                {[
                    { id: 'benchmark', label: 'Comparativa y Tabla de Posiciones (P1 & P3)', icon: Trophy },
                    { id: 'extractor', label: 'LLM Extractor de Preferencias (R5 / P2)', icon: Sparkles },
                    { id: 'explainer', label: 'LLM Explicador y Reprogramación (R6 / I4)', icon: MessageSquare },
                ].map((t) => (
                    <button
                        key={t.id}
                        onClick={() => setTab(t.id)}
                        className={`flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 transition-colors ${
                            tab === t.id
                                ? 'border-blue-600 text-blue-600'
                                : 'border-transparent text-gray-500 hover:text-gray-700'
                        }`}
                    >
                        <t.icon size={16} />
                        {t.label}
                    </button>
                ))}
            </div>

            {/* TAB 1: BENCHMARK */}
            {tab === 'benchmark' && (
                <div className="space-y-6">
                    <div className="bg-white p-5 rounded-xl shadow-sm border flex flex-wrap items-end gap-4">
                        <div>
                            <label className="block text-xs font-medium text-gray-600 mb-1">Instancia</label>
                            <select value={benchInstance} onChange={(e) => setBenchInstance(e.target.value)} className="border rounded-lg px-3 py-2 text-sm">
                                <option value="I1">I1 · ITC-2007 (Muestra)</option>
                                <option value="I2">I2 · ITIID 7º Cuatrimestre</option>
                                <option value="I3">I3 · ITIID Completo + Compartidos</option>
                                <option value="I4">I4 · Escenario de Cambio</option>
                            </select>
                        </div>
                        <div>
                            <label className="block text-xs font-medium text-gray-600 mb-1">Escenario base</label>
                            <select value={benchScenario} onChange={(e) => setBenchScenario(e.target.value)} className="border rounded-lg px-3 py-2 text-sm">
                                <option value="A">A · Prioriza Estudiantes</option>
                                <option value="B">B · Prioriza Docentes</option>
                                <option value="C">C · Equilibrio</option>
                            </select>
                        </div>
                        <div>
                            <label className="block text-xs font-medium text-gray-600 mb-1">Límite (s)</label>
                            <input type="number" min="1" max="30" value={benchTime} onChange={(e) => setBenchTime(e.target.value)} className="border rounded-lg px-3 py-2 text-sm w-20" />
                        </div>
                        <div>
                            <label className="block text-xs font-medium text-gray-600 mb-1">Corridas AG</label>
                            <input type="number" min="1" max="15" value={benchGaRuns} onChange={(e) => setBenchGaRuns(e.target.value)} className="border rounded-lg px-3 py-2 text-sm w-20" />
                        </div>
                        <button
                            onClick={runBenchmark}
                            disabled={benchLoading}
                            className={`px-5 py-2 rounded-lg text-white font-medium flex items-center gap-2 ${benchLoading ? 'bg-gray-400' : 'bg-blue-600 hover:bg-blue-700'}`}
                        >
                            {benchLoading ? <Loader size={16} className="animate-spin" /> : <Play size={16} />}
                            {benchLoading ? 'Evaluando métodos...' : 'Ejecutar Comparativa'}
                        </button>
                    </div>

                    {benchError && <div className="bg-red-50 text-red-700 p-4 rounded-lg border border-red-200">{benchError}</div>}

                    {benchResult && (
                        <div className="space-y-6">
                            <div className="bg-white p-5 rounded-xl shadow-sm border overflow-x-auto">
                                <div className="flex justify-between items-center mb-4">
                                    <h3 className="font-bold text-gray-800 flex items-center gap-2">
                                        <Trophy className="text-amber-500" size={20} />
                                        Tabla de Posiciones · {benchResult.instance_id}
                                    </h3>
                                    <span className="text-xs text-gray-500">
                                        {benchResult.summary.courses} cursos · {benchResult.summary.total_sessions} sesiones · {benchResult.summary.rooms} aulas/labs
                                    </span>
                                </div>
                                <table className="w-full text-sm">
                                    <thead>
                                        <tr className="bg-slate-700 text-white text-left">
                                            <th className="p-2">#</th>
                                            <th className="p-2">Método</th>
                                            <th className="p-2">Factible</th>
                                            <th className="p-2">Viol. Duras</th>
                                            <th className="p-2">Penal. Blanda</th>
                                            <th className="p-2">Horas Muertas Est.</th>
                                            <th className="p-2">Huecos Doc.</th>
                                            <th className="p-2">% Pref.</th>
                                            <th className="p-2">Tiempo (s)</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {benchResult.leaderboard.map((row) => (
                                            <tr key={row.rank} className="border-b hover:bg-gray-50">
                                                <td className="p-2 font-bold">{row.rank}</td>
                                                <td className="p-2 font-medium">{row.label}</td>
                                                <td className="p-2">
                                                    {row.feasible ? (
                                                        <span className="inline-flex items-center gap-1 text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full text-xs font-medium">
                                                            <CheckCircle2 size={14} /> Válido
                                                        </span>
                                                    ) : (
                                                        <span className="inline-flex items-center gap-1 text-rose-700 bg-rose-50 px-2 py-0.5 rounded-full text-xs font-medium">
                                                            <XCircle size={14} /> Inválido
                                                        </span>
                                                    )}
                                                </td>
                                                <td className="p-2 font-semibold">{row.hard_violations}</td>
                                                <td className="p-2 font-semibold text-blue-700">{row.soft_penalty}</td>
                                                <td className="p-2">{row.student_idle_hours}</td>
                                                <td className="p-2">{row.teacher_idle_hours}</td>
                                                <td className="p-2">{row.preferences_satisfied_pct}%</td>
                                                <td className="p-2">{row.elapsed_seconds}s</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>

                            {/* Chart */}
                            <div className="bg-white p-5 rounded-xl shadow-sm border">
                                <h4 className="font-semibold text-gray-700 mb-3 flex items-center gap-2">
                                    <BarChart3 size={18} /> Comparación Visual: Penalización Blanda y Violaciones Duras
                                </h4>
                                <div className="h-72">
                                    <ResponsiveContainer width="100%" height="100%">
                                        <BarChart data={benchResult.leaderboard}>
                                            <CartesianGrid strokeDasharray="3 3" />
                                            <XAxis dataKey="label" tick={{ fontSize: 10 }} interval={0} angle={-15} textAnchor="end" height={60} />
                                            <YAxis />
                                            <Tooltip />
                                            <Legend />
                                            <Bar dataKey="soft_penalty" name="Penalización Blanda" fill="#2563eb" />
                                            <Bar dataKey="hard_violations" name="Violaciones Duras" fill="#e11d48" />
                                        </BarChart>
                                    </ResponsiveContainer>
                                </div>
                            </div>

                            {benchResult.i4_reschedule && (
                                <div className="bg-indigo-50 border border-indigo-200 p-4 rounded-xl">
                                    <h4 className="font-bold text-indigo-900">Resultado Estabilidad I4</h4>
                                    <p className="text-sm text-indigo-800 mt-1">{benchResult.i4_reschedule.summary}</p>
                                </div>
                            )}
                        </div>
                    )}
                </div>
            )}

            {/* TAB 2: R5 EXTRACTOR */}
            {tab === 'extractor' && (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                    <div className="bg-white p-5 rounded-xl shadow-sm border space-y-4">
                        <h3 className="font-bold text-gray-800">Convertir Preferencia en Español → Restricciones JSON (R5)</h3>
                        <div>
                            <label className="block text-xs font-medium text-gray-600 mb-1">ID Docente</label>
                            <input
                                type="number"
                                value={prefTeacherId}
                                onChange={(e) => setPrefTeacherId(e.target.value)}
                                className="border rounded-lg px-3 py-2 text-sm w-32"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-medium text-gray-600 mb-1">Preferencia escrita en español</label>
                            <textarea
                                rows={3}
                                value={prefText}
                                onChange={(e) => setPrefText(e.target.value)}
                                className="border rounded-lg p-3 text-sm w-full"
                            />
                        </div>
                        <button
                            onClick={runExtract}
                            disabled={extractLoading}
                            className="bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-medium flex items-center gap-2"
                        >
                            {extractLoading ? <Loader size={16} className="animate-spin" /> : <Sparkles size={16} />}
                            Extraer Restricciones
                        </button>

                        {extracted.length > 0 && (
                            <div className="space-y-2 pt-2 border-t">
                                <p className="text-xs font-semibold text-amber-700">
                                    Pendientes de revisión humana (proveedor: {extractProvider}):
                                </p>
                                {extracted.map((c, idx) => (
                                    <div key={idx} className="p-3 bg-amber-50 border border-amber-200 rounded-lg flex justify-between items-center gap-2 text-xs">
                                        <div>
                                            <span className="font-bold text-gray-800">{c.type}</span> · docente #{c.teacher_id}
                                            {c.day !== null && c.day !== undefined && ` · día=${c.day}`}
                                            {c.hour_start !== null && c.hour_start !== undefined && ` · horas=${c.hour_start}-${c.hour_end}`}
                                            {c.value !== null && c.value !== undefined && ` · valor=${c.value}`}
                                            <span className="ml-2 px-1.5 py-0.5 rounded bg-white border">{c.hard ? 'DURA' : 'BLANDA'}</span>
                                        </div>
                                        <button
                                            onClick={() => approveConstraint(c)}
                                            className="bg-emerald-600 hover:bg-emerald-700 text-white px-2.5 py-1 rounded flex items-center gap-1"
                                        >
                                            <Check size={14} /> Aprobar
                                        </button>
                                    </div>
                                ))}
                            </div>
                        )}

                        {savedPrefs.length > 0 && (
                            <div className="space-y-2 pt-3 border-t">
                                <h4 className="text-xs font-bold text-gray-700">Preferencias Aprobadas Activas ({savedPrefs.length})</h4>
                                {savedPrefs.map((p) => (
                                    <div key={p.id} className="p-2 bg-emerald-50 border border-emerald-200 rounded flex justify-between items-center text-xs">
                                        <span><strong>{p.type}</strong> (doc #{p.teacher_id}) — {p.source_text}</span>
                                        <button onClick={() => removeSavedPref(p.id)} className="text-rose-600 hover:underline">Quitar</button>
                                    </div>
                                ))}
                            </div>
                        )}
                    </div>

                    <div className="bg-white p-5 rounded-xl shadow-sm border space-y-4">
                        <div className="flex justify-between items-center">
                            <h3 className="font-bold text-gray-800">Evaluación Precisión, Recall y F1 (Pregunta P2)</h3>
                            <button
                                onClick={runEvalR5}
                                disabled={r5EvalLoading}
                                className="bg-indigo-600 hover:bg-indigo-700 text-white px-4 py-2 rounded-lg text-sm font-medium flex items-center gap-2"
                            >
                                {r5EvalLoading ? <Loader size={16} className="animate-spin" /> : <Play size={16} />}
                                Evaluar Dataset Anotado
                            </button>
                        </div>

                        {r5Eval && (
                            <div className="space-y-4">
                                <div className="grid grid-cols-4 gap-2 text-center">
                                    <div className="p-3 bg-blue-50 rounded-lg">
                                        <div className="text-xs text-gray-500">Precisión</div>
                                        <div className="text-xl font-bold text-blue-700">{(r5Eval.overall_micro.precision * 100).toFixed(1)}%</div>
                                    </div>
                                    <div className="p-3 bg-emerald-50 rounded-lg">
                                        <div className="text-xs text-gray-500">Recall</div>
                                        <div className="text-xl font-bold text-emerald-700">{(r5Eval.overall_micro.recall * 100).toFixed(1)}%</div>
                                    </div>
                                    <div className="p-3 bg-purple-50 rounded-lg">
                                        <div className="text-xs text-gray-500">Micro F1</div>
                                        <div className="text-xl font-bold text-purple-700">{(r5Eval.overall_micro.f1 * 100).toFixed(1)}%</div>
                                    </div>
                                    <div className="p-3 bg-amber-50 rounded-lg">
                                        <div className="text-xs text-gray-500">Macro F1</div>
                                        <div className="text-xl font-bold text-amber-700">{(r5Eval.macro_f1 * 100).toFixed(1)}%</div>
                                    </div>
                                </div>

                                <table className="w-full text-xs">
                                    <thead>
                                        <tr className="bg-gray-100 text-left">
                                            <th className="p-2">Tipo de Restricción</th>
                                            <th className="p-2">TP / FP / FN</th>
                                            <th className="p-2">Precisión</th>
                                            <th className="p-2">Recall</th>
                                            <th className="p-2">F1</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {Object.entries(r5Eval.by_constraint_type).map(([k, m]) => (
                                            <tr key={k} className="border-b">
                                                <td className="p-2 font-mono">{k}</td>
                                                <td className="p-2">{m.tp} / {m.fp} / {m.fn}</td>
                                                <td className="p-2">{m.precision}</td>
                                                <td className="p-2">{m.recall}</td>
                                                <td className="p-2 font-bold">{m.f1}</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </div>
                </div>
            )}

            {/* TAB 3: R6 EXPLAINER & I4 RESCHEDULING */}
            {tab === 'explainer' && (
                <div className="space-y-6">
                    {reprogError && <div className="bg-red-50 text-red-700 p-4 rounded-lg border border-red-200">{reprogError}</div>}

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                        {/* Conflict Explainer */}
                        <div className="bg-white p-5 rounded-xl shadow-sm border space-y-4">
                            <div className="flex justify-between items-center">
                                <h3 className="font-bold text-gray-800 flex items-center gap-2">
                                    <ShieldAlert size={18} className="text-blue-600" /> Explicador de Conflictos (P4)
                                </h3>
                                <button
                                    onClick={runExplainCurrent}
                                    disabled={explainLoading}
                                    className="bg-slate-700 hover:bg-slate-800 text-white px-4 py-2 rounded-lg text-sm flex items-center gap-2"
                                >
                                    {explainLoading ? <Loader size={16} className="animate-spin" /> : <MessageSquare size={16} />}
                                    Explicar Horario Actual
                                </button>
                            </div>
                            {explanation ? (
                                <div className="space-y-3 text-sm">
                                    <pre className="whitespace-pre-wrap bg-gray-50 p-4 rounded-lg border text-gray-800 font-sans">
                                        {explanation.explanation}
                                    </pre>
                                    {explanation.recommendations?.length > 0 && (
                                        <div className="bg-blue-50 p-3 rounded-lg border border-blue-200">
                                            <div className="font-semibold text-blue-900 mb-1">Ajustes sugeridos:</div>
                                            <ul className="list-disc pl-5 text-blue-800 space-y-1">
                                                {explanation.recommendations.map((r, i) => <li key={i}>{r}</li>)}
                                            </ul>
                                        </div>
                                    )}
                                </div>
                            ) : (
                                <p className="text-sm text-gray-500">
                                    Haz clic en "Explicar Horario Actual" para traducir el reporte del validador a lenguaje natural y obtener propuestas de ajuste.
                                </p>
                            )}
                        </div>

                        {/* I4 Rescheduling */}
                        <div className="bg-white p-5 rounded-xl shadow-sm border space-y-4">
                            <h3 className="font-bold text-gray-800 flex items-center gap-2">
                                <RefreshCw size={18} className="text-emerald-600" /> Reprogramación Ante Cambios (Escenario I4)
                            </h3>
                            <p className="text-xs text-gray-500">
                                Escribe un cambio de coordinación en español. R6 lo traduce a parche JSON y CP-SAT re-optimiza moviendo lo menos posible.
                            </p>
                            <input
                                type="text"
                                value={changeRequest}
                                onChange={(e) => setChangeRequest(e.target.value)}
                                className="border rounded-lg px-3 py-2 text-sm w-full"
                                placeholder='Ej: "El docente Hugo E. Treviño ya no puede los miércoles"'
                            />
                            <button
                                onClick={runReprogramI4}
                                disabled={reprogLoading}
                                className="bg-emerald-600 hover:bg-emerald-700 text-white px-4 py-2 rounded-lg text-sm font-medium flex items-center gap-2"
                            >
                                {reprogLoading ? <Loader size={16} className="animate-spin" /> : <RefreshCw size={16} />}
                                Aplicar Cambio y Reprogramar (CP-SAT)
                            </button>

                            {reprogResult && (
                                <div className="space-y-3 pt-2 border-t text-sm">
                                    <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-lg text-emerald-900 font-medium">
                                        {reprogResult.summary}
                                    </div>
                                    {reprogResult.reschedule_result?.validation?.stability && (
                                        <div className="grid grid-cols-3 gap-2 text-center text-xs">
                                            <div className="p-2 bg-gray-50 rounded border">
                                                <div className="text-gray-500">Sesiones Movidas</div>
                                                <div className="text-lg font-bold text-amber-600">
                                                    {reprogResult.reschedule_result.validation.stability.moved_sessions}
                                                </div>
                                            </div>
                                            <div className="p-2 bg-gray-50 rounded border">
                                                <div className="text-gray-500">Sin Cambios</div>
                                                <div className="text-lg font-bold text-emerald-600">
                                                    {reprogResult.reschedule_result.validation.stability.kept_same_slot}
                                                </div>
                                            </div>
                                            <div className="p-2 bg-gray-50 rounded border">
                                                <div className="text-gray-500">Estabilidad</div>
                                                <div className="text-lg font-bold text-blue-600">
                                                    {reprogResult.reschedule_result.validation.stability.stability_pct}%
                                                </div>
                                            </div>
                                        </div>
                                    )}
                                </div>
                            )}
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};

export default AILab;
