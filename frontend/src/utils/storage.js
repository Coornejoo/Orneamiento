import { INITIAL_COURSES, INITIAL_TEACHERS } from './initialData';

const STORAGE_KEYS = {
    TEACHERS: 'utp_teachers',
    ROOMS: 'utp_rooms',
    COURSES: 'utp_courses',
    CONSTRAINTS: 'utp_constraints',
    SCHEDULE: 'utp_schedule',
    STUDENTS: 'utp_students',
    SCHEDULE_ROOMS: 'utp_schedule_rooms',
    // Additive keys for Python AI Engine (R1-R6)
    AI_INSTANCE: 'utp_ai_instance',
    AI_VALIDATION: 'utp_ai_validation',
    AI_PREFERENCES: 'utp_ai_preferences',
    AI_LAST_META: 'utp_ai_last_meta',
};

// Inicializar estudiantes por cuatrimestre con valores por defecto
const getDefaultStudents = () => {
    const students = {};
    for (let i = 1; i <= 10; i++) {
        students[i] = 0;
    }
    return students;
};

export const storage = {
    getTeachers: () => {
        try {
            const stored = localStorage.getItem(STORAGE_KEYS.TEACHERS);
            return stored ? JSON.parse(stored) : INITIAL_TEACHERS;
        } catch (e) {
            console.error("Error parsing teachers from storage", e);
            return INITIAL_TEACHERS;
        }
    },
    setTeachers: (data) => localStorage.setItem(STORAGE_KEYS.TEACHERS, JSON.stringify(data)),

    getRooms: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.ROOMS) || '[]'),
    setRooms: (data) => localStorage.setItem(STORAGE_KEYS.ROOMS, JSON.stringify(data)),

    getCourses: () => {
        try {
            const stored = localStorage.getItem(STORAGE_KEYS.COURSES);
            return stored ? JSON.parse(stored) : INITIAL_COURSES;
        } catch (e) {
            console.error("Error parsing courses from storage", e);
            return INITIAL_COURSES;
        }
    },
    setCourses: (data) => localStorage.setItem(STORAGE_KEYS.COURSES, JSON.stringify(data)),

    getConstraints: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.CONSTRAINTS) || '[]'),
    setConstraints: (data) => localStorage.setItem(STORAGE_KEYS.CONSTRAINTS, JSON.stringify(data)),

    getSchedule: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.SCHEDULE) || 'null'),
    setSchedule: (data) => localStorage.setItem(STORAGE_KEYS.SCHEDULE, JSON.stringify(data)),

    getStudents: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.STUDENTS) || JSON.stringify(getDefaultStudents())),
    setStudents: (data) => localStorage.setItem(STORAGE_KEYS.STUDENTS, JSON.stringify(data)),

    getScheduleRooms: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.SCHEDULE_ROOMS) || '[]'),
    setScheduleRooms: (data) => localStorage.setItem(STORAGE_KEYS.SCHEDULE_ROOMS, JSON.stringify(data)),

    // Additive AI Engine helpers
    getAIInstance: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.AI_INSTANCE) || 'null'),
    setAIInstance: (data) => localStorage.setItem(STORAGE_KEYS.AI_INSTANCE, JSON.stringify(data)),

    getAIValidation: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.AI_VALIDATION) || 'null'),
    setAIValidation: (data) => localStorage.setItem(STORAGE_KEYS.AI_VALIDATION, JSON.stringify(data)),

    getAIPreferences: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.AI_PREFERENCES) || '[]'),
    setAIPreferences: (data) => localStorage.setItem(STORAGE_KEYS.AI_PREFERENCES, JSON.stringify(data)),

    getAILastMeta: () => JSON.parse(localStorage.getItem(STORAGE_KEYS.AI_LAST_META) || 'null'),
    setAILastMeta: (data) => localStorage.setItem(STORAGE_KEYS.AI_LAST_META, JSON.stringify(data)),
};
