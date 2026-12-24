// Put bytecode in the wheels, so a visitor's browser does not compile Vimny.
//
//   node web/precompile.mjs <pyodide dir> <wheel>...
//
// Every visit starts a fresh interpreter on an empty filesystem, so Python
// would compile the whole game from source each time: about two seconds of a
// six-second start, thrown away when the tab closes. Bytecode only loads in the exact Python that
// wrote it, so the compiling is done here by the same Pyodide the page serves.
//
// The .py files stay in the wheel. If the bytecode is ever refused, the game
// still starts, only slower, and tracebacks keep their source lines.

import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [pyodideDir, ...wheels] = process.argv.slice(2);
if (!pyodideDir || !wheels.length) {
  console.error('usage: node web/precompile.mjs <pyodide dir> <wheel>...');
  process.exit(2);
}

const indexURL = path.resolve(pyodideDir) + path.sep;
const { loadPyodide } = await import(pathToFileURL(indexURL + 'pyodide.mjs').href);
const py = await loadPyodide({ indexURL });

const precompile = await py.runPythonAsync(`
import importlib._bootstrap_external as _be
import importlib.util, io, zipfile

def precompile(data):
    src = zipfile.ZipFile(io.BytesIO(bytes(data)))
    out, n = io.BytesIO(), 0
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as dst:
        for info in src.infolist():
            if '__pycache__/' in info.filename:
                continue                       # ours from an earlier run
            body = src.read(info)
            dst.writestr(info, body, zipfile.ZIP_DEFLATED)
            if not info.filename.endswith('.py'):
                continue
            code = compile(body, info.filename, 'exec', dont_inherit=True)
            # Unchecked hash: unpacking a wheel sets new mtimes, and a
            # timestamped .pyc would be thrown out for not matching.
            pyc = _be._code_to_hash_pyc(code, importlib.util.source_hash(body), False)
            dst.writestr(importlib.util.cache_from_source(info.filename), bytes(pyc))
            n += 1
    return n, out.getvalue()

precompile
`);

for (const wheel of wheels) {
  const result = precompile(new Uint8Array(fs.readFileSync(wheel)));
  const [count, bytes] = result.toJs();
  fs.writeFileSync(`${wheel}.tmp`, bytes);
  fs.renameSync(`${wheel}.tmp`, wheel);
  console.log(`  ${path.basename(wheel)}: ${count} modules, ${Math.round(bytes.length / 1024)} KB`);
}
