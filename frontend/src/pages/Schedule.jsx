import React, { useState, useEffect, useRef } from 'react';
import { storage } from '../utils/storage';
import { TIME_SLOTS } from '../utils/initialData';
import {
    Play, Loader, Download, FileSpreadsheet, FileText, Table2, Network,
    CalendarDays, Upload, CheckCircle2, AlertTriangle, Users, DoorOpen, List
} from 'lucide-react';
import * as XLSX from 'xlsx';
import { jsPDF } from 'jspdf';
import autoTable from 'jspdf-autotable';
import ScheduleGraph from '../components/ScheduleGraph';
import ScheduleMatrix from '../components/ScheduleMatrix';

const API = 'http://localhost:3001';

const Schedule = () => {
    const [loading, setLoading] = useState(false);
    const [schedule, setSchedule] = useState(storage.getSchedule());
    const [error, setError] = useState(null);
    const [selectedRoom, setSelectedRoom] = useState(null);
    const [selectedTeacherId, setSelectedTeacherId] = useState(null);
    const [selectedPhysRoomId, setSelectedPhysRoomId] = useState(null);

    const [rooms, setRooms] = useState([]);           // Groups (virtual rooms in legacy mode)
    const [physicalRooms, setPhysicalRooms] = useState([]);
    const [courses, setCourses] = useState([]);
    const [teachers, setTeachers] = useState([]);
    const [viewMode, setViewMode] = useState('schedule'); // 'schedule' | 'teacher' | 'room' | 'sabana' | 'matrix' | 'graph'

    // New AI Engine controls (additive; C++ legacy stays intact)
    const [engine, setEngine] = useState('cpsat_C');
    const [dataSource, setDataSource] = useState('local'); // 'local' | 'I1' | 'I2' | 'I3' | 'I4' | 'excel'
    const [aiInstance, setAiInstance] = useState(() => storage.getAIInstance());
    const [validation, setValidation] = useState(() => storage.getAIValidation());
    const [lastMeta, setLastMeta] = useState(() => storage.getAILastMeta());
    const [exportLoading, setExportLoading] = useState(false);
    const fileInputRef = useRef(null);

    const days = aiInstance?.metadata?.days || ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes'];
    const hours = aiInstance?.metadata?.time_slots || TIME_SLOTS;
    const breakHours = new Set(aiInstance?.metadata?.break_hours || [4, 8, 13]);

    useEffect(() => {
        const savedAI = storage.getAIInstance();
        if (savedAI && savedAI.groups?.length) {
            hydrateFromAIInstance(savedAI);
        } else {
            const initialCourses = storage.getCourses();
            const initialStudents = storage.getStudents();
            const initialTeachers = storage.getTeachers();
            setTeachers(initialTeachers);
            try {
                const { virtualRooms, expandedCourses } = generateVirtualGroups(initialStudents, initialCourses);
                setRooms(virtualRooms);
                setCourses(expandedCourses);
            } catch (e) {
                setCourses(initialCourses);
                setRooms([]);
            }
        }
        const savedSchedule = storage.getSchedule();
        if (savedSchedule) setSchedule(savedSchedule);
    }, []);

    useEffect(() => {
        if (rooms.length > 0 && !selectedRoom) setSelectedRoom(rooms[0]?.id);
    }, [rooms]);

    useEffect(() => {
        if (teachers.length > 0 && !selectedTeacherId) setSelectedTeacherId(teachers[0]?.id);
    }, [teachers]);

    useEffect(() => {
        if (physicalRooms.length > 0 && !selectedPhysRoomId) setSelectedPhysRoomId(physicalRooms[0]?.id);
    }, [physicalRooms]);

    const hydrateFromAIInstance = (inst) => {
        setAiInstance(inst);
        storage.setAIInstance(inst);
        setTeachers(inst.teachers || []);
        setRooms(inst.groups || []);
        setPhysicalRooms(inst.rooms || []);
        setCourses(inst.courses || []);
        if (inst.groups?.length) setSelectedRoom(inst.groups[0].id);
        if (inst.teachers?.length) setSelectedTeacherId(inst.teachers[0].id);
        if (inst.rooms?.length) setSelectedPhysRoomId(inst.rooms[0].id);
    };

    const generateVirtualGroups = (studentsByQuarter, allCourses) => {
        const virtualRooms = [];
        const expandedCourses = [];
        const GROUP_CAPACITY = 35;

        for (let q = 1; q <= 10; q++) {
            const studentCount = studentsByQuarter[q] || 0;
            if (studentCount === 0) continue;

            const numGroups = Math.ceil(studentCount / GROUP_CAPACITY);
            const quarterCourses = allCourses.filter(c => parseInt(c.cuatrimestre) === q);

            for (let i = 0; i < numGroups; i++) {
                const groupIndex = i + 1;
                const groupId = (q * 100) + groupIndex;
                const groupName = `${q}-${groupIndex}`;

                virtualRooms.push({
                    id: groupId,
                    name: groupName,
                    capacity: GROUP_CAPACITY,
                    group_id: groupId
                });

                quarterCourses.forEach(course => {
                    expandedCourses.push({
                        ...course,
                        group_id: groupId,
                        id: course.id * 1000 + groupId
                    });
                });
            }
        }
        return { virtualRooms, expandedCourses };
    };

    const handleImportExcel = async (event) => {
        const file = event.target.files?.[0];
        if (!file) return;
        setLoading(true);
        setError(null);
        try {
            const base64 = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result.split(',')[1]);
                reader.onerror = reject;
                reader.readAsDataURL(file);
            });
            const resp = await fetch(`${API}/api/py/import-excel`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ file_base64: base64 }),
            });
            const data = await resp.json();
            if (data.error) throw new Error(data.error);
            hydrateFromAIInstance(data.instance);
            setDataSource('excel');
            if (data.warnings?.length) {
                setError(`Excel importado con advertencias: ${data.warnings.slice(0, 3).join(' | ')}`);
            }
        } catch (err) {
            setError(err.message);
        } finally {
            setLoading(false);
            event.target.value = '';
        }
    };

    const generateSchedule = async () => {
        setLoading(true);
        setError(null);

        try {
            // Option A: Legacy C++ Backtracking Solver (100% preserved)
            if (engine === 'cpp_legacy' && dataSource === 'local') {
                const studentsByQuarter = storage.getStudents();
                const allCourses = storage.getCourses();
                const { virtualRooms, expandedCourses } = generateVirtualGroups(studentsByQuarter, allCourses);

                if (virtualRooms.length === 0) {
                    throw new Error("No hay alumnos registrados. Ve a 'Datos' -> 'Alumnos' o elige una instancia (I1-I4).");
                }

                const payload = {
                    teachers: storage.getTeachers(),
                    rooms: virtualRooms,
                    courses: expandedCourses,
                    constraints: storage.getConstraints(),
                };

                const response = await fetch(`${API}/api/solve`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
                const result = await response.json();
                if (result.error) throw new Error(result.error);

                setSchedule(result.schedule);
                storage.setSchedule(result.schedule);
                setRooms(virtualRooms);
                storage.setScheduleRooms(virtualRooms);
                setCourses(expandedCourses);
                setPhysicalRooms([]);
                setAiInstance(null);
                storage.setAIInstance(null);
                setLastMeta({ method: 'C++ Backtracking (Original)', scenario: '-', elapsed: '-' });
                storage.setAILastMeta({ method: 'C++ Backtracking (Original)', scenario: '-', elapsed: '-' });
                if (virtualRooms.length > 0) setSelectedRoom(virtualRooms[0].id);
                return;
            }

            // Option B: New Python Optimization Engines (CP-SAT A/B/C, GA, Hill Climbing, MRV, LLM Direct)
            let method = 'cpsat';
            let scenario = 'C';
            let gaRuns = 1;
            if (engine.startsWith('cpsat_')) {
                method = 'cpsat';
                scenario = engine.split('_')[1];
            } else if (engine === 'ga_10') {
                method = 'ga';
                gaRuns = 10;
            } else {
                method = engine;
            }

            const body = { method, scenario, ga_runs: gaRuns, time_limit: 10 };

            if (dataSource === 'local') {
                const studentsByQuarter = storage.getStudents();
                const allCourses = storage.getCourses();
                const { virtualRooms, expandedCourses } = generateVirtualGroups(studentsByQuarter, allCourses);
                if (virtualRooms.length === 0) {
                    throw new Error("No hay alumnos en 'Datos'. Registra alumnos o selecciona la instancia I2 / I3 arriba.");
                }
                body.instance = {
                    teachers: storage.getTeachers(),
                    rooms: virtualRooms,
                    courses: expandedCourses,
                    constraints: storage.getConstraints(),
                    preferences: storage.getAIPreferences(),
                };
            } else if (dataSource === 'excel' && aiInstance) {
                body.instance = {
                    ...aiInstance,
                    preferences: [...(aiInstance.preferences || []), ...storage.getAIPreferences()],
                };
            } else {
                body.instance_key = dataSource;
            }

            const resp = await fetch(`${API}/api/py/solve`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            const result = await resp.json();
            if (result.error) throw new Error(result.error);

            if (result.instance) hydrateFromAIInstance(result.instance);
            setSchedule(result.assignments || []);
            storage.setSchedule(result.assignments || []);
            setValidation(result.validation || null);
            storage.setAIValidation(result.validation || null);
            const metaInfo = {
                method: result.method,
                scenario: result.scenario,
                status: result.status,
                elapsed: result.elapsed_seconds,
            };
            setLastMeta(metaInfo);
            storage.setAILastMeta(metaInfo);
        } catch (err) {
            console.error(err);
            setError(err.message || "Error al conectar con el servidor.");
        } finally {
            setLoading(false);
        }
    };

    // Unified cell lookup supporting both legacy (room_id=group) and AI schema (group_id + physical room_id)
    const getCellDataForGroup = (groupId, dayIndex, hourIndex) => {
        if (!schedule) return null;
        const currentSlot = dayIndex * hours.length + hourIndex;
        const item = schedule.find((s) => {
            const sl = s.slot ?? s.start_slot;
            const gid = s.group_id ?? s.room_id;
            return sl === currentSlot && gid === groupId;
        });
        if (!item) return null;
        const course = courses.find(c => c.id === item.course_id);
        const teacher = teachers.find(t => t.id === (item.teacher_id ?? course?.teacher_id));
        const physRoom = physicalRooms.find(r => r.id === item.room_id);
        const grp = rooms.find(r => r.id === groupId);
        return {
            course: course?.name || `Curso ${item.course_id}`,
            teacher: teacher?.name || 'Sin profesor',
            room: physRoom?.name || grp?.name || `Aula ${item.room_id}`,
        };
    };

    const getCellDataForTeacher = (teacherId, dayIndex, hourIndex) => {
        if (!schedule) return null;
        const currentSlot = dayIndex * hours.length + hourIndex;
        const item = schedule.find((s) => {
            const sl = s.slot ?? s.start_slot;
            const course = courses.find(c => c.id === s.course_id);
            const tid = s.teacher_id ?? course?.teacher_id;
            return sl === currentSlot && tid === teacherId;
        });
        if (!item) return null;
        const course = courses.find(c => c.id === item.course_id);
        const grp = rooms.find(r => r.id === (item.group_id ?? item.room_id));
        const physRoom = physicalRooms.find(r => r.id === item.room_id);
        return {
            course: course?.name || `Curso ${item.course_id}`,
            group: grp?.name || `Grupo ${item.group_id ?? ''}`,
            room: physRoom?.name || `Aula ${item.room_id}`,
        };
    };

    const getCellDataForRoom = (roomId, dayIndex, hourIndex) => {
        if (!schedule) return null;
        const currentSlot = dayIndex * hours.length + hourIndex;
        const item = schedule.find((s) => (s.slot ?? s.start_slot) === currentSlot && s.room_id === roomId);
        if (!item) return null;
        const course = courses.find(c => c.id === item.course_id);
        const grp = rooms.find(r => r.id === (item.group_id ?? item.room_id));
        const teacher = teachers.find(t => t.id === (item.teacher_id ?? course?.teacher_id));
        return {
            course: course?.name || `Curso ${item.course_id}`,
            group: grp?.name || `Grupo ${item.group_id ?? ''}`,
            teacher: teacher?.name || 'Sin profesor',
        };
    };

    // Python R1 4-view Excel / PDF exporter
    const exportPython = async (format, view) => {
        if (!schedule || !aiInstance) {
            if (format === 'xlsx') exportAllToXLSX();
            else exportAllToPDF();
            return;
        }
        setExportLoading(true);
        try {
            const resp = await fetch(`${API}/api/py/export`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ instance: aiInstance, assignments: schedule, format, view }),
            });
            const data = await resp.json();
            if (data.error) throw new Error(data.error);
            const bytes = Uint8Array.from(atob(data.file_base64), c => c.charCodeAt(0));
            const blob = new Blob([bytes], { type: data.mime });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = data.filename;
            a.click();
            URL.revokeObjectURL(url);
        } catch (err) {
            setError(`Error al exportar: ${err.message}`);
        } finally {
            setExportLoading(false);
        }
    };

    // Legacy JS Exports preserved for local C++ mode
    const exportAllToXLSX = () => {
        if (!schedule) return;
        const wb = XLSX.utils.book_new();
        rooms.forEach(room => {
            const wsData = [['HORARIO DE CLASES'], [`Grupo: ${room.name}`], [''], ['Hora', ...days]];
            hours.forEach((hour, hIdx) => {
                const row = [hour];
                days.forEach((_, dIdx) => {
                    const c = getCellDataForGroup(room.id, dIdx, hIdx);
                    row.push(c ? `${c.course}\n${c.teacher}\n[${c.room}]` : '-');
                });
                wsData.push(row);
            });
            const ws = XLSX.utils.aoa_to_sheet(wsData);
            XLSX.utils.book_append_sheet(wb, ws, room.name.replace(/[^a-zA-Z0-9]/g, '_').substring(0, 31));
        });
        XLSX.writeFile(wb, 'Horarios_Todos_Grupos.xlsx');
    };

    const exportAllToPDF = () => {
        if (!schedule) return;
        const doc = new jsPDF('landscape', 'mm', 'a4');
        rooms.forEach((room, idx) => {
            if (idx > 0) doc.addPage();
            doc.setFontSize(16);
            doc.text(`HORARIO - Grupo ${room.name}`, 148, 15, { align: 'center' });
            const body = hours.map((hour, hIdx) => [
                hour,
                ...days.map((_, dIdx) => {
                    const c = getCellDataForGroup(room.id, dIdx, hIdx);
                    return c ? `${c.course}\n${c.teacher}\n[${c.room}]` : '-';
                }),
            ]);
            autoTable(doc, { head: [['Hora', ...days]], body, startY: 22, theme: 'grid', styles: { fontSize: 7.5, halign: 'center' } });
        });
        doc.save('Horarios_Todos_Grupos.pdf');
    };

    const renderGrid = (title, subtitle, cellGetter) => (
        <>
            <div className="bg-gradient-to-r from-slate-700 to-slate-800 text-white p-4 rounded-t-xl">
                <h3 className="text-xl font-bold text-center">{title}</h3>
                <p className="text-center text-slate-300">{subtitle}</p>
            </div>
            <div className="bg-white rounded-b-xl shadow-sm border border-gray-100 overflow-x-auto -mt-6">
                <table className="w-full border-collapse">
                    <thead>
                        <tr className="bg-slate-600 text-white">
                            <th className="border border-slate-500 px-3 py-3 text-sm font-semibold">Hora</th>
                            {days.map(day => (
                                <th key={day} className="border border-slate-500 px-3 py-3 text-sm font-semibold">{day}</th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {hours.map((hour, hourIndex) => {
                            const isBreak = breakHours.has(hourIndex) || hour.includes('(Receso)');
                            return (
                                <tr key={hourIndex} className={isBreak ? 'bg-gray-200' : (hourIndex % 2 === 0 ? 'bg-gray-50' : 'bg-white')}>
                                    <td className="border border-gray-300 px-3 py-2.5 text-xs font-medium text-gray-700 whitespace-nowrap">{hour}</td>
                                    {isBreak ? (
                                        <td colSpan={days.length} className="border border-gray-300 px-2 py-2 text-xs text-center font-bold text-gray-500 tracking-wider">RECESO</td>
                                    ) : (
                                        days.map((_, dayIndex) => {
                                            const cell = cellGetter(dayIndex, hourIndex);
                                            return (
                                                <td key={dayIndex} className={`border border-gray-300 px-2 py-2 text-xs text-center ${cell ? 'bg-blue-50' : ''}`}>
                                                    {cell ? (
                                                        <div className="space-y-0.5">
                                                            <div className="font-semibold text-gray-800">{cell.course}</div>
                                                            {cell.teacher && <div className="text-gray-600">{cell.teacher}</div>}
                                                            {cell.group && <div className="text-indigo-600 font-medium">Grupo {cell.group}</div>}
                                                            <div className="text-gray-500 text-[11px]">{cell.room}</div>
                                                        </div>
                                                    ) : (
                                                        <span className="text-gray-300">-</span>
                                                    )}
                                                </td>
                                            );
                                        })
                                    )}
                                </tr>
                            );
                        })}
                    </tbody>
                </table>
            </div>
        </>
    );

    const sabanaRows = (schedule || [])
        .slice()
        .sort((a, b) => (a.slot ?? a.start_slot) - (b.slot ?? b.start_slot))
        .map((a) => {
            const slot = a.slot ?? a.start_slot;
            const d = Math.floor(slot / hours.length);
            const h = slot % hours.length;
            const c = courses.find(x => x.id === a.course_id);
            const t = teachers.find(x => x.id === (a.teacher_id ?? c?.teacher_id));
            const g = rooms.find(x => x.id === (a.group_id ?? a.room_id));
            const pr = physicalRooms.find(x => x.id === a.room_id);
            return {
                day: days[d] || d,
                hour: hours[h] || h,
                cuat: c?.cuatrimestre || '-',
                group: g?.name || a.group_id,
                course: c?.name || a.course_id,
                teacher: t?.name || '-',
                room: pr?.name || g?.name || a.room_id,
            };
        });

    return (
        <div className="p-8 space-y-6">
            {/* Top Bar: Engine & Source Selector */}
            <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-100 flex flex-wrap justify-between items-end gap-4">
                <div className="flex flex-wrap items-end gap-4">
                    <div>
                        <label className="block text-xs font-semibold text-gray-600 mb-1">Fuente de Datos</label>
                        <select value={dataSource} onChange={(e) => setDataSource(e.target.value)} className="border rounded-lg px-3 py-2 text-sm">
                            <option value="local">Mis Datos Actuales (Local)</option>
                            <option value="I2">Instancia I2 · ITIID 7º Cuatrimestre</option>
                            <option value="I3">Instancia I3 · ITIID Completo + Compartidos</option>
                            <option value="I1">Instancia I1 · ITC-2007</option>
                            <option value="I4">Instancia I4 · Escenario de Cambio</option>
                            {aiInstance && <option value="excel">Instancia Activa / Excel Importado</option>}
                        </select>
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-gray-600 mb-1">Motor de Optimización</label>
                        <select value={engine} onChange={(e) => setEngine(e.target.value)} className="border rounded-lg px-3 py-2 text-sm">
                            <option value="cpsat_C">OR-Tools CP-SAT · Escenario C (Equilibrio)</option>
                            <option value="cpsat_A">OR-Tools CP-SAT · Escenario A (Estudiantes)</option>
                            <option value="cpsat_B">OR-Tools CP-SAT · Escenario B (Docentes)</option>
                            <option value="ga_10">Algoritmo Genético (R3 · 10 corridas)</option>
                            <option value="hill_climbing">Búsqueda Local · Hill Climbing (R4)</option>
                            <option value="backtracking_mrv">Backtracking Heurístico MRV (R4)</option>
                            <option value="cpp_legacy">Backtracking C++ (Tu Solver Original)</option>
                            <option value="llm_direct">LLM Directo sin Validador (Prueba P1)</option>
                        </select>
                    </div>
                    <input ref={fileInputRef} type="file" accept=".xlsx" className="hidden" onChange={handleImportExcel} />
                    <button
                        onClick={() => fileInputRef.current?.click()}
                        className="px-3 py-2 rounded-lg border border-gray-300 text-gray-700 hover:bg-gray-50 text-sm flex items-center gap-2"
                    >
                        <Upload size={16} /> Importar Excel
                    </button>
                </div>

                <button
                    onClick={generateSchedule}
                    disabled={loading}
                    className={`px-6 py-2.5 rounded-lg text-white font-medium flex items-center ${loading ? 'bg-gray-400' : 'bg-blue-600 hover:bg-blue-700'}`}
                >
                    {loading ? <Loader className="animate-spin mr-2" size={18} /> : <Play className="mr-2" size={18} />}
                    {loading ? 'Optimizando...' : 'Generar Horario'}
                </button>
            </div>

            {error && (
                <div className="bg-red-50 text-red-700 p-4 rounded-lg border border-red-200 text-sm">{error}</div>
            )}

            {/* Official Validator Summary Banner */}
            {validation && (
                <div className={`p-4 rounded-xl border ${validation.feasible ? 'bg-emerald-50 border-emerald-200' : 'bg-rose-50 border-rose-200'}`}>
                    <div className="flex flex-wrap items-center justify-between gap-4">
                        <div className="flex items-center gap-2">
                            {validation.feasible ? (
                                <CheckCircle2 className="text-emerald-600" size={22} />
                            ) : (
                                <AlertTriangle className="text-rose-600" size={22} />
                            )}
                            <div>
                                <div className="font-bold text-gray-800 text-sm">
                                    Validador Oficial: {validation.feasible ? 'HORARIO VÁLIDO (0 violaciones duras)' : `INVÁLIDO (${validation.hard_violations_total} violaciones duras)`}
                                </div>
                                {lastMeta && (
                                    <div className="text-xs text-gray-600">
                                        Motor: <strong>{lastMeta.method}</strong> · Escenario {lastMeta.scenario} · Tiempo: {lastMeta.elapsed}s
                                    </div>
                                )}
                            </div>
                        </div>
                        <div className="flex flex-wrap gap-3 text-xs">
                            <span className="bg-white px-3 py-1.5 rounded-lg border font-medium">Penalización Blanda: <strong>{validation.soft_penalty_total}</strong></span>
                            <span className="bg-white px-3 py-1.5 rounded-lg border">Horas Muertas Est.: <strong>{validation.metrics?.student_idle_hours}</strong></span>
                            <span className="bg-white px-3 py-1.5 rounded-lg border">Huecos Doc.: <strong>{validation.metrics?.teacher_idle_hours}</strong></span>
                            <span className="bg-white px-3 py-1.5 rounded-lg border">Desajustes Aula/Lab: <strong>{validation.metrics?.room_type_mismatches}</strong></span>
                            <span className="bg-white px-3 py-1.5 rounded-lg border">Preferencias: <strong>{validation.metrics?.preferences_satisfied_pct}%</strong></span>
                        </div>
                    </div>
                </div>
            )}

            {!schedule && !loading && (
                <div className="text-center py-16 text-gray-500 bg-white rounded-xl border">
                    No hay horario generado. Selecciona fuente y motor arriba, y haz clic en <strong>Generar Horario</strong>.
                </div>
            )}

            {schedule && schedule.length > 0 && (
                <div className="space-y-6">
                    {/* Export Controls (4 views: Sabana, Docente, Grupo, Aula + Completo) */}
                    <div className="flex flex-wrap items-center justify-between gap-4 bg-white p-4 rounded-xl shadow-sm border border-gray-100">
                        <div className="flex flex-wrap items-center gap-2">
                            {[
                                { id: 'schedule', label: 'Por Grupo', icon: CalendarDays },
                                { id: 'teacher', label: 'Por Docente', icon: Users },
                                { id: 'room', label: 'Por Aula', icon: DoorOpen },
                                { id: 'sabana', label: 'Sábana General', icon: List },
                                { id: 'matrix', label: 'Matriz', icon: Table2 },
                                { id: 'graph', label: 'Grafo', icon: Network },
                            ].map((v) => (
                                <button
                                    key={v.id}
                                    onClick={() => setViewMode(v.id)}
                                    className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium transition-all ${
                                        viewMode === v.id
                                            ? 'bg-blue-600 text-white shadow'
                                            : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                                    }`}
                                >
                                    <v.icon size={15} />
                                    {v.label}
                                </button>
                            ))}
                        </div>

                        <div className="flex flex-wrap gap-2">
                            <button
                                disabled={exportLoading}
                                onClick={() => exportPython('xlsx', viewMode === 'schedule' ? 'grupo' : viewMode === 'teacher' ? 'docente' : viewMode === 'room' ? 'aula' : viewMode === 'sabana' ? 'sabana' : 'all')}
                                className="flex items-center gap-1.5 px-3 py-2 bg-emerald-600 text-white rounded-lg hover:bg-emerald-700 text-xs font-medium"
                            >
                                <FileSpreadsheet size={15} /> Excel (Vista)
                            </button>
                            <button
                                disabled={exportLoading}
                                onClick={() => exportPython('pdf', viewMode === 'schedule' ? 'grupo' : viewMode === 'teacher' ? 'docente' : viewMode === 'room' ? 'aula' : viewMode === 'sabana' ? 'sabana' : 'all')}
                                className="flex items-center gap-1.5 px-3 py-2 bg-rose-500 text-white rounded-lg hover:bg-rose-600 text-xs font-medium"
                            >
                                <FileText size={15} /> PDF (Vista)
                            </button>
                            <button
                                disabled={exportLoading}
                                onClick={() => exportPython('xlsx', 'all')}
                                className="flex items-center gap-1.5 px-3 py-2 bg-teal-700 text-white rounded-lg hover:bg-teal-800 text-xs font-medium"
                                title="Sábana general + docente + grupo + aula"
                            >
                                <Download size={15} /> Excel Completo (4 Vistas)
                            </button>
                            <button
                                disabled={exportLoading}
                                onClick={() => exportPython('pdf', 'all')}
                                className="flex items-center gap-1.5 px-3 py-2 bg-slate-700 text-white rounded-lg hover:bg-slate-800 text-xs font-medium"
                                title="Sábana general + docente + grupo + aula"
                            >
                                <Download size={15} /> PDF Completo (4 Vistas)
                            </button>
                        </div>
                    </div>

                    {/* VIEW 1: BY GROUP */}
                    {viewMode === 'schedule' && (
                        <>
                            <div className="bg-white p-3 rounded-xl border flex items-center gap-3">
                                <label className="text-sm font-medium text-gray-700">Seleccionar Grupo:</label>
                                <select
                                    value={selectedRoom || ''}
                                    onChange={(e) => setSelectedRoom(parseInt(e.target.value))}
                                    className="border rounded-lg px-3 py-1.5 text-sm"
                                >
                                    {rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
                                </select>
                            </div>
                            {renderGrid(
                                'HORARIO DE CLASES · POR GRUPO',
                                `Grupo: ${rooms.find(r => r.id === selectedRoom)?.name || ''}`,
                                (d, h) => getCellDataForGroup(selectedRoom, d, h)
                            )}
                        </>
                    )}

                    {/* VIEW 2: BY TEACHER */}
                    {viewMode === 'teacher' && (
                        <>
                            <div className="bg-white p-3 rounded-xl border flex items-center gap-3">
                                <label className="text-sm font-medium text-gray-700">Seleccionar Docente:</label>
                                <select
                                    value={selectedTeacherId || ''}
                                    onChange={(e) => setSelectedTeacherId(parseInt(e.target.value))}
                                    className="border rounded-lg px-3 py-1.5 text-sm"
                                >
                                    {teachers.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
                                </select>
                            </div>
                            {renderGrid(
                                'HORARIO DE CLASES · POR DOCENTE',
                                `Docente: ${teachers.find(t => t.id === selectedTeacherId)?.name || ''}`,
                                (d, h) => getCellDataForTeacher(selectedTeacherId, d, h)
                            )}
                        </>
                    )}

                    {/* VIEW 3: BY PHYSICAL ROOM / LAB */}
                    {viewMode === 'room' && (
                        <>
                            <div className="bg-white p-3 rounded-xl border flex items-center gap-3">
                                <label className="text-sm font-medium text-gray-700">Seleccionar Aula / Laboratorio:</label>
                                <select
                                    value={selectedPhysRoomId || ''}
                                    onChange={(e) => setSelectedPhysRoomId(parseInt(e.target.value))}
                                    className="border rounded-lg px-3 py-1.5 text-sm"
                                >
                                    {(physicalRooms.length ? physicalRooms : rooms).map(r => (
                                        <option key={r.id} value={r.id}>
                                            {r.name} {r.room_type ? `(${r.room_type} · cap ${r.capacity})` : ''}
                                        </option>
                                    ))}
                                </select>
                            </div>
                            {renderGrid(
                                'HORARIO DE CLASES · POR AULA / LABORATORIO',
                                `Espacio: ${(physicalRooms.length ? physicalRooms : rooms).find(r => r.id === selectedPhysRoomId)?.name || ''}`,
                                (d, h) => getCellDataForRoom(selectedPhysRoomId, d, h)
                            )}
                        </>
                    )}

                    {/* VIEW 4: SABANA GENERAL ITIID */}
                    {viewMode === 'sabana' && (
                        <div className="bg-white rounded-xl shadow-sm border overflow-x-auto">
                            <div className="bg-slate-800 text-white p-4">
                                <h3 className="text-lg font-bold text-center">SÁBANA GENERAL DE HORARIO · ITIID</h3>
                                <p className="text-center text-xs text-slate-300">{sabanaRows.length} sesiones programadas</p>
                            </div>
                            <table className="w-full text-xs">
                                <thead>
                                    <tr className="bg-slate-600 text-white text-left">
                                        <th className="p-2.5">Día</th>
                                        <th className="p-2.5">Horario</th>
                                        <th className="p-2.5">Cuatri</th>
                                        <th className="p-2.5">Grupo</th>
                                        <th className="p-2.5">Asignatura</th>
                                        <th className="p-2.5">Docente</th>
                                        <th className="p-2.5">Aula / Lab</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {sabanaRows.map((r, i) => (
                                        <tr key={i} className="border-b hover:bg-blue-50">
                                            <td className="p-2 font-medium">{r.day}</td>
                                            <td className="p-2 whitespace-nowrap">{r.hour}</td>
                                            <td className="p-2">{r.cuat}</td>
                                            <td className="p-2 font-semibold">{r.group}</td>
                                            <td className="p-2">{r.course}</td>
                                            <td className="p-2">{r.teacher}</td>
                                            <td className="p-2 text-indigo-700 font-medium">{r.room}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}

                    {/* EXISTING VIEWS PRESERVED */}
                    {viewMode === 'matrix' && (
                        <ScheduleMatrix schedule={schedule} courses={courses} teachers={teachers} rooms={rooms} />
                    )}
                    {viewMode === 'graph' && (
                        <ScheduleGraph schedule={schedule} courses={courses} teachers={teachers} rooms={rooms} />
                    )}
                </div>
            )}
        </div>
    );
};

export default Schedule;
