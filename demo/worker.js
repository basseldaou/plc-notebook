// Runs Python with the virtual PLC beside the page, so that the page always reacts at once.
"use strict";
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.4/full/";
const HASH = "sha384-wkkA2EvfjhI/Ka1xso+9XYjVf5am63bStLbKX4X5gkFcHcfY5QLUMsFf7AsnoXCU";
const LOCK = '{"info":{"abi_version":"2025_0","arch":"wasm32","platform":"emscripten_4_0_9","python":"3.13.2","version":"0.29.4"},"packages":{}}';

// Fetch everything at the same time. Pyodide itself would ask for one file after the other.
const wasm = fetch(PYODIDE + "pyodide.asm.wasm");
const script = fetch(PYODIDE + "pyodide.js", { integrity: HASH }).then(r => r.blob());
fetch(PYODIDE + "pyodide.asm.js").then(r => r.blob()).catch(() => {});
for (const p of [wasm, script]) p.catch(() => {});           // reported below
const load = self.fetch.bind(self);
let first = true;
self.fetch = (url, options) => {
  if (first && String(url).endsWith("pyodide.asm.wasm")) { first = false; return wasm; }
  return load(url, options);
};

let plc = null;
async function start(library, url) {
  // From the page itself, or as a file of its own.
  const bytes = library ? Uint8Array.from(atob(library), c => c.charCodeAt(0))
    : load(url).then(r => { if (!r.ok) throw new Error("python.zip is missing"); return r.arrayBuffer(); });
  importScripts(URL.createObjectURL(await script));
  await wasm;
  postMessage({ stage: "Starting the virtual PLC…" });
  const py = await loadPyodide({ indexURL: PYODIDE, lockFileContents: LOCK, stdLibURL: URL.createObjectURL(new Blob([await bytes])) });
  plc = py.pyimport("browser");
  plc.host = text => postMessage(text);
}

self.onmessage = async ({ data: m }) => {
  try {
    if (m.op === "start") { await start(m.library, m.url); postMessage({ ready: true }); }
    else if (m.op === "run") postMessage({ id: m.id, result: await plc.run_cell(m.notebook, m.cell, m.code) });
    else if (m.op === "receive") plc.receive(m.widget, m.content);
    else if (m.op === "restart") plc.restart(m.notebook);
  } catch (e) {
    postMessage({ id: m.id, failed: String(e.message ?? e), op: m.op });
  }
};
