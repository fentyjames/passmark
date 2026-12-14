/* KernelClient — owns the Pyodide Web Worker: spawn, run-by-id, timeout, interrupt, restart. */
const WORKER_URL = '/static/js/labs/kernel.worker.js?v=5';
const CELL_TIMEOUT_MS = 30000;
// Fallback so a worker that never reports ready (and never errors) still settles
// start() into an error state instead of hanging. Generous: a cold Pyodide load
// fetches ~10MB of wasm; a real offline-uncached load fails fast via init-error.
const SPAWN_TIMEOUT_MS = 60000;

class KernelClient {
  constructor({ onStatus = () => {}, onStream = () => {}, onInstall = () => {} } = {}) {
    this.onStatus = onStatus;
    this.onStream = onStream;
    this.onInstall = onInstall;
    this.worker = null;
    this._state = 'idle';
    this._pending = new Map();     // id -> { resolve, timer }
    this._seq = 0;
    this._env = [];
    this.loadedPackages = [];
    this._spawning = null;
    this._envResolve = null;
    this._mounts = new Map();   // name -> Uint8Array — kept so datasets survive a respawn
  }

  get state() { return this._state; }
  _setState(s) { this._state = s; this.onStatus(s); }

  async start() {
    if (this._state === 'ready' || this._state === 'busy') return;
    if (this._spawning) return this._spawning;
    this._spawning = this._spawn().finally(() => { this._spawning = null; });
    return this._spawning;
  }

  _spawn() {
    return new Promise((resolve, reject) => {
      this._setState('loading');
      let settled = false;
      const fail = (err) => {
        if (settled) return; settled = true;
        clearTimeout(spawnTimer);
        try { if (this.worker) this.worker.terminate(); } catch {}
        this.worker = null;
        this._setState('error');
        reject(err);
      };
      const spawnTimer = setTimeout(
        () => fail(new Error('Python runtime did not start in time.')),
        SPAWN_TIMEOUT_MS,
      );
      this.worker = new Worker(WORKER_URL);
      this.worker.onmessage = (e) => {
        // The worker failed to load Pyodide — surface it as a rejected start().
        if (e.data && e.data.type === 'init-error') { fail(new Error(e.data.error || 'Python runtime failed to load.')); return; }
        this._onMessage(e.data, () => {
          if (settled) return; settled = true;
          clearTimeout(spawnTimer);
          resolve();
        });
      };
      this.worker.onerror = () => fail(new Error('worker failed to start'));
      this.worker.postMessage({ type: 'init' });
    });
  }

  _onMessage(msg, spawnResolve) {
    switch (msg.type) {
      case 'ready':
        this._setState('ready');
        if (spawnResolve) spawnResolve();
        return;
      case 'env-loaded':
        this.loadedPackages = Array.from(new Set([...this.loadedPackages, ...msg.loaded]));
        if (this._envResolve) { const r = this._envResolve; this._envResolve = null; r(); }
        return;
      case 'install':
        this.onInstall(msg.pkg);
        if (!this.loadedPackages.includes(msg.pkg)) this.loadedPackages.push(msg.pkg);
        return;
      case 'stream':
        this.onStream(msg);
        return;
      case 'result': {
        const p = this._pending.get(msg.id);
        if (p) {
          clearTimeout(p.timer);
          this._pending.delete(msg.id);
          if (this._pending.size === 0) this._setState('ready');
          p.resolve({ result: msg.result, html: msg.html || '', imgs: msg.imgs || [], vars: msg.vars || [], error: msg.error || '', interrupted: false });
        }
        return;
      }
    }
  }

  loadEnv(packages) {
    if (!packages || !packages.length) return Promise.resolve();
    this._env = packages.slice();
    return new Promise(async (resolve) => {
      try { await this.start(); }
      catch { resolve(); return; }
      this._envResolve = resolve;
      this.worker.postMessage({ type: 'loadEnv', packages });
    });
  }

  run(code, { timeoutMs = CELL_TIMEOUT_MS } = {}) {
    return new Promise(async (resolve) => {
      try {
        await this.start();
      } catch {
        resolve({ result: '', imgs: [], error: 'Connect once to download the Python runtime.', interrupted: false });
        return;
      }
      const id = 'r' + (++this._seq);
      this._setState('busy');
      const timer = setTimeout(
        () => this._stopRun(id, `Execution stopped after ${Math.round(timeoutMs / 1000)} seconds.`),
        timeoutMs,
      );
      this._pending.set(id, { resolve, timer });
      this.worker.postMessage({ type: 'run', id, code });
    });
  }

  _stopRun(id, message) {
    const pendings = Array.from(this._pending.entries());
    this._respawn();
    for (const [pid, p] of pendings) {
      clearTimeout(p.timer);
      p.resolve({ result: '', imgs: [], error: pid === id ? message : 'Stopped.', interrupted: true });
    }
  }

  interrupt() {
    const pendings = Array.from(this._pending.entries());
    this._respawn();
    for (const [, p] of pendings) {
      p.resolve({ result: '', imgs: [], error: 'Stopped.', interrupted: true });
    }
  }

  restart() { this.interrupt(); }   // respawn (below) reloads env; user variables are cleared

  async mount(name, bytes) {
    await this.start();
    // Retain a copy so the file can be re-mounted after a respawn (timeout /
    // restart wipes the worker FS). We DON'T transfer the buffer — the worker
    // structured-clones it, leaving our kept copy intact.
    this._mounts.set(name, bytes);
    return this._postMount(name, bytes);
  }

  _postMount(name, bytes) {
    return new Promise((resolve) => {
      if (!this.worker) { resolve(); return; }
      const handler = (e) => {
        if (e.data && e.data.type === 'mounted' && e.data.name === name) {
          this.worker.removeEventListener('message', handler); resolve();
        }
      };
      this.worker.addEventListener('message', handler);
      this.worker.postMessage({ type: 'mount', name, bytes });
    });
  }

  _remountAll() {
    if (!this._mounts.size || !this.worker) return;
    for (const [name, bytes] of this._mounts) this._postMount(name, bytes).catch(() => {});
  }

  _respawn() {
    for (const [, p] of this._pending) { clearTimeout(p.timer); }
    if (this._envResolve) { const r = this._envResolve; this._envResolve = null; r(); }
    try { if (this.worker) this.worker.terminate(); } catch {}
    this.worker = null;
    this.loadedPackages = [];
    this._pending.clear();
    this._spawning = null;
    this._state = 'idle';
    this.onStatus('idle');
    // Fresh worker + reload env + re-mount datasets in the background; run() awaits start() anyway.
    this.start().then(() => { if (this._env.length) this.loadEnv(this._env); this._remountAll(); }).catch(() => {});
  }
}

window.KernelClient = KernelClient;
