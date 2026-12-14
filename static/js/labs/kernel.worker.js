/* Code Labs kernel — Pyodide runs inside this Web Worker, off the main thread. */
const PYODIDE_INDEX = '/static/pyodide/';
let pyodide = null;
let ready = false;

async function init() {
  if (ready) return;
  importScripts(PYODIDE_INDEX + 'pyodide.js');
  pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });
  // Force AGG so plots become PNGs instead of touching a (non-existent) DOM,
  // and install the figure-capture helper used after every run.
  await pyodide.runPythonAsync(`
import os
os.environ['MPLBACKEND'] = 'AGG'
import warnings
warnings.filterwarnings('ignore', message='Matplotlib is currently using agg')
import base64, io, json, sys
def __al_figs():
    if 'matplotlib' not in sys.modules:
        return '[]'
    import matplotlib.pyplot as plt
    out = []
    for num in plt.get_fignums():
        buf = io.BytesIO()
        plt.figure(num).savefig(buf, format='png', dpi=110, bbox_inches='tight')
        out.append(base64.b64encode(buf.getvalue()).decode())
    plt.close('all')
    return json.dumps(out)
def __al_html(v):
    fn = getattr(type(v), '_repr_html_', None)
    if fn is None:
        return ''
    try:
        return v._repr_html_() or ''
    except Exception:
        return ''

import types as __al_types
def __al_vars():
    g = globals()
    skip = {'__al_figs', '__al_html', '__al_vars'}
    out = []
    for name, v in list(g.items()):
        if name.startswith('_') or name in skip:
            continue
        if isinstance(v, __al_types.ModuleType) or callable(v):
            continue
        info = ''
        try:
            if hasattr(v, 'shape'):
                info = 'shape ' + str(tuple(v.shape))
            elif hasattr(v, '__len__'):
                info = 'len ' + str(len(v))
            else:
                r = repr(v)
                info = r[:40] + ('…' if len(r) > 40 else '')
        except Exception:
            info = ''
        out.append({'name': name, 'type': type(v).__name__, 'info': info})
    out.sort(key=lambda d: d['name'])
    return json.dumps(out)

import base64 as __al_b64, mimetypes as __al_mt, os as __al_os
class __AlMedia:
    """Inline media (image / video / audio / pdf) from a file in the kernel FS."""
    def __init__(self, path):
        self.path = path
    def _resolve(self):
        p = self.path
        if __al_os.path.exists(p):
            return p
        for alt in ('/data/' + p, '/data/' + __al_os.path.basename(p)):
            if __al_os.path.exists(alt):
                return alt
        return p
    def _repr_html_(self):
        p = self._resolve()
        with open(p, 'rb') as f:
            data = f.read()
        mime = __al_mt.guess_type(p)[0] or 'application/octet-stream'
        url = 'data:%s;base64,%s' % (mime, __al_b64.b64encode(data).decode())
        name = __al_os.path.basename(p)
        if mime.startswith('image/'):
            return '<img src="%s" alt="%s" style="max-width:100%%;height:auto">' % (url, name)
        if mime.startswith('video/'):
            return '<video src="%s" controls style="max-width:100%%"></video>' % url
        if mime.startswith('audio/'):
            return '<audio src="%s" controls></audio>' % url
        if mime == 'application/pdf':
            return '<embed src="%s" type="application/pdf" style="width:100%%;height:480px">' % url
        return '<a href="%s" download="%s">Download %s</a>' % (url, name, name)
def show(path):
    """show('7.png') / show('clip.mp4') — render a local file inline in the cell."""
    return __AlMedia(path)

def __al_img(v):
    for m in ('_repr_png_', '_repr_jpeg_'):
        if getattr(type(v), m, None) is None:
            continue
        try:
            d = getattr(v, m)()
        except Exception:
            continue
        if not d:
            continue
        if isinstance(d, str):
            return d
        try:
            return __al_b64.b64encode(d).decode()
        except Exception:
            return ''
    return ''
`);
  ready = true;
}

async function microInstall(pkg) {
  await pyodide.loadPackage('micropip');
  const micropip = pyodide.pyimport('micropip');
  await micropip.install(pkg);
  micropip.destroy();
}

async function loadEnv(packages) {
  await init();
  const loaded = [];
  for (const p of packages || []) {
    try {
      await pyodide.loadPackage(p);
      loaded.push(p);
    } catch {
      try { await microInstall(p); loaded.push(p); } catch {}
    }
  }
  return loaded;
}

function cleanTraceback(msg) {
  const i = msg.indexOf('Traceback (most recent call last)');
  return i >= 0 ? msg.slice(i) : msg;
}

async function run(id, code) {
  await init();
  pyodide.setStdout({ batched: s => post({ type: 'stream', id, stream: 'out', text: s + '\n' }) });
  pyodide.setStderr({ batched: s => post({ type: 'stream', id, stream: 'out', text: s + '\n' }) });
  let result = '', err = '', imgs = [], html = '';
  try {
    await pyodide.loadPackagesFromImports(code);
    let value;
    try {
      value = await pyodide.runPythonAsync(code);
    } catch (e) {
      // Smart dependency manager: auto-install a missing module and retry once.
      const m = /ModuleNotFoundError: No module named '([\w.]+)'/.exec(e.message || '');
      if (!m) throw e;
      const pkg = m[1].split('.')[0];
      post({ type: 'install', id, pkg });
      await microInstall(pkg);
      value = await pyodide.runPythonAsync(code);
    }
    if (value !== undefined) {
      result = String(value);
      // Capture the rich HTML repr BEFORE destroying the proxy.
      try { html = pyodide.globals.get('__al_html')(value) || ''; } catch { html = ''; }
      // No HTML repr? Try an image repr (PIL.Image / IPython.display.Image) and
      // render it inline like a plot output.
      if (!html) {
        let imgRepr = '';
        try { imgRepr = pyodide.globals.get('__al_img')(value) || ''; } catch { imgRepr = ''; }
        if (imgRepr) { imgs.push('data:image/png;base64,' + imgRepr); result = ''; }
      }
      if (value && typeof value.destroy === 'function') { try { value.destroy(); } catch {} }
    }
    imgs = imgs.concat(JSON.parse(pyodide.globals.get('__al_figs')()).map(b => 'data:image/png;base64,' + b));
  } catch (e) {
    err = cleanTraceback(e.message || String(e));
  }
  // Always report the variable namespace, even after an exception.
  let vars = [];
  try { vars = JSON.parse(pyodide.globals.get('__al_vars')()); } catch { vars = []; }
  post({ type: 'result', id, result, html, imgs, vars, error: err });
}

function post(msg) { self.postMessage(msg); }

self.onmessage = async (e) => {
  const { type, id, code, packages } = e.data || {};
  try {
    if (type === 'init') { await init(); post({ type: 'ready' }); }
    else if (type === 'loadEnv') { post({ type: 'env-loaded', loaded: await loadEnv(packages) }); }
    else if (type === 'run') { await run(id, code); }
    else if (type === 'mount') {
      await init();
      try { pyodide.FS.mkdir('/data'); } catch {}
      pyodide.FS.writeFile('/data/' + e.data.name, e.data.bytes);
      // Also drop it in the Python working directory so RELATIVE paths resolve:
      // pd.read_csv("foo.csv") / "./foo.csv" as well as "/data/foo.csv".
      try { pyodide.FS.writeFile(e.data.name, e.data.bytes); } catch {}
      post({ type: 'mounted', name: e.data.name });
    }
  } catch (err) {
    const error = cleanTraceback((err && err.message) || String(err));
    // A failure while loading Pyodide (init) must NOT masquerade as a run result
    // — the client awaits 'ready' to resolve start(); an unhandled init failure
    // would otherwise hang start() forever (silent spinner). Signal it distinctly.
    if (type === 'init') post({ type: 'init-error', error });
    else post({ type: 'result', id, result: '', html: '', imgs: [], vars: [], error });
  }
};
