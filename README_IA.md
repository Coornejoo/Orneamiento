# Extensión de IA y Optimización · Proyecto Final ITIID

Tu proyecto original (`backend/solver.cpp`, `server/server.js`, `frontend/`) permanece intacto. Todo lo solicitado para Fundamentos de IA (7.º cuatrimestre) se agregó de forma modular en `python_engine/` y se integró a Node.js y React.

## Instalación rápida (Python)
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

## Configurar LLM (opcional)
Copia `.env.example` a `.env` y define `LLM_PROVIDER`:
- `offline` (por defecto, sin costo ni dependencias externas)
- `ollama` (modelo local con `OLLAMA_URL` y `OLLAMA_MODEL`)
- `openai` (`OPENAI_API_KEY` y `OPENAI_MODEL`)
- `gemini` (`GEMINI_API_KEY` y `GEMINI_MODEL`)

## Comandos CLI (Python puro)
```powershell
# Regenerar kit común (plantilla Excel, I1-I4, preferencias anotadas)
.\.venv\Scripts\python.exe -m python_engine.cli init-kit

# Importar y validar plantilla Excel -> JSON común
.\.venv\Scripts\python.exe -m python_engine.cli import-excel kit_comun\plantilla_itiid.xlsx --out-json instancia.json

# Resolver con CP-SAT (A/B/C), AG, Hill Climbing, MRV, C++ o LLM directo + exportar 4 vistas (Excel y PDF)
.\.venv\Scripts\python.exe -m python_engine.cli solve --instance I3 --method cpsat --scenario C --export-dir exports

# Comparar todos los métodos bajo el mismo validador (Tabla de posiciones P1/P3)
.\.venv\Scripts\python.exe -m python_engine.cli benchmark --instance I2 --ga-runs 10 --time-limit 5 --scenarios-abc --out-json benchmark_I2.json

# Evaluar Precisión, Recall y F1 del extractor de preferencias (R5 / P2)
.\.venv\Scripts\python.exe -m python_engine.cli eval-r5
```

## Interfaz Web (React + Node)
Ejecuta tu `run_project.bat` habitual (o `npm start` en `server/` y `npm run dev` en `frontend/`):
- **Horarios**: elige tu solver C++ original o cualquier motor Python (CP-SAT A/B/C, AG 10 corridas, Hill Climbing, MRV, LLM directo), importa Excel, visualiza el reporte del Validador Oficial y exporta las 4 vistas (Sábana general, Docente, Grupo, Aula) en Excel y PDF.
- **IA y Comparativa**: tabla de posiciones con gráficas, extractor LLM de preferencias con revisión humana + F1 (R5), explicador de conflictos y reprogramación I4 (R6).
