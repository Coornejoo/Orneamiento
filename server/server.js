const express = require('express');
const bodyParser = require('body-parser');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const cors = require('cors');

const app = express();
const PORT = 3001;
const PROJECT_ROOT = path.join(__dirname, '..');

app.use(cors());
app.use(bodyParser.json({ limit: '25mb' }));

// =========================================================================
// LEGACY ENDPOINT (INTACT): Original C++ Backtracking Solver
// =========================================================================
app.post('/api/solve', (req, res) => {
    const { teachers, rooms, courses, constraints } = req.body;

    // Convert JSON to "Simplified Protocol" for C++
    let inputString = "";

    teachers.forEach(t => {
        inputString += `TEACHER ${t.id} ${t.name.replace(/\s+/g, '_')}\n`;
    });

    rooms.forEach(r => {
        // Pass group_id (default to 0 if not present)
        inputString += `ROOM ${r.id} ${r.name.replace(/\s+/g, '_')} ${r.capacity} ${r.group_id || 0}\n`;
    });

    courses.forEach(c => {
        // Pass group_id (cuatrimestre)
        inputString += `COURSE ${c.id} ${c.name.replace(/\s+/g, '_')} ${c.teacher_id || 0} ${c.students || 0} ${c.weekly_sessions || c.duration || 1} ${c.group_id || c.cuatrimestre || 0}\n`;
    });

    if (constraints) {
        constraints.forEach(c => {
            inputString += `CONSTRAINT ${c.teacher_id} ${c.slot_id}\n`;
        });
    }

    inputString += "END\n";

    // Spawn C++ process
    const solverPath = path.join(__dirname, '../backend/solver.exe');
    const solver = spawn(solverPath);

    let stdoutData = "";
    let stderrData = "";

    solver.stdin.write(inputString);
    solver.stdin.end();

    solver.stdout.on('data', (data) => {
        stdoutData += data.toString();
    });

    solver.stderr.on('data', (data) => {
        stderrData += data.toString();
    });

    solver.on('close', (code) => {
        if (code !== 0) {
            console.error(`Solver exited with code ${code}`);
            console.error(stderrData);
            return res.status(500).json({ error: "Solver failed", details: stderrData });
        }

        try {
            const result = JSON.parse(stdoutData);
            res.json(result);
        } catch (e) {
            console.error("Failed to parse solver output:", stdoutData);
            res.status(500).json({ error: "Invalid output from solver", raw: stdoutData });
        }
    });
});

// =========================================================================
// NEW PYTHON ENGINE BRIDGE (R1-R6 + Official Validator + Benchmark)
// =========================================================================
function resolvePythonExecutable() {
    const candidates = [
        path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe'),
        path.join(PROJECT_ROOT, '.venv', 'bin', 'python'),
        'python',
        'python3',
    ];
    for (const cand of candidates) {
        if (cand === 'python' || cand === 'python3' || fs.existsSync(cand)) {
            return cand;
        }
    }
    return 'python';
}

function runPythonRpc(payload) {
    return new Promise((resolve, reject) => {
        const pyExe = resolvePythonExecutable();
        const proc = spawn(pyExe, ['-m', 'python_engine.cli', 'rpc'], {
            cwd: PROJECT_ROOT,
            env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
        });

        let stdout = '';
        let stderr = '';

        proc.stdout.on('data', (d) => { stdout += d.toString('utf8'); });
        proc.stderr.on('data', (d) => { stderr += d.toString('utf8'); });
        proc.on('error', (err) => reject(err));

        proc.on('close', (code) => {
            if (code !== 0 && !stdout.trim()) {
                return reject(new Error(stderr || `Python process exited with code ${code}`));
            }
            try {
                const parsed = JSON.parse(stdout.trim());
                resolve(parsed);
            } catch (e) {
                reject(new Error(`Invalid JSON from python_engine: ${stdout.slice(0, 300)} | stderr: ${stderr.slice(0, 300)}`));
            }
        });

        proc.stdin.write(JSON.stringify(payload));
        proc.stdin.end();
    });
}

async function rpcRoute(res, payload) {
    try {
        const data = await runPythonRpc(payload);
        if (data && data.error) {
            return res.status(400).json(data);
        }
        return res.json(data);
    } catch (err) {
        console.error('Python engine error:', err.message);
        return res.status(500).json({ error: err.message });
    }
}

app.post('/api/py/solve', (req, res) => rpcRoute(res, { action: 'solve', ...req.body }));
app.post('/api/py/validate', (req, res) => rpcRoute(res, { action: 'validate', ...req.body }));
app.post('/api/py/benchmark', (req, res) => rpcRoute(res, { action: 'benchmark', ...req.body }));
app.post('/api/py/import-excel', (req, res) => rpcRoute(res, { action: 'import_excel', ...req.body }));
app.post('/api/py/export', (req, res) => rpcRoute(res, { action: 'export', ...req.body }));
app.post('/api/py/llm/extract', (req, res) => rpcRoute(res, { action: 'llm_extract', ...req.body }));
app.post('/api/py/llm/eval-r5', (req, res) => rpcRoute(res, { action: 'llm_eval_r5', ...req.body }));
app.post('/api/py/llm/explain', (req, res) => rpcRoute(res, { action: 'llm_explain', ...req.body }));
app.post('/api/py/llm/reprogram', (req, res) => rpcRoute(res, { action: 'llm_reprogram', ...req.body }));

app.get('/api/py/instance/:key', (req, res) =>
    rpcRoute(res, {
        action: 'get_instance',
        instance_key: req.params.key,
        anonymized: req.query.anonymized === 'true',
    })
);

app.listen(PORT, () => {
    console.log(`Server running on http://localhost:${PORT} (C++ legacy + Python AI Engine)`);
});
