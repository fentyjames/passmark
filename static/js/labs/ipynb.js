/* AlIpynb — pure converter between the Code Labs cell schema and Jupyter nbformat v4.
   No kernel, DOM, or Alpine dependency. */
(function () {
  function _uid() { return 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }

  // nbformat stores `source`/`text` as a list of lines, each terminated by \n except the last.
  function splitLines(src) {
    const s = String(src == null ? '' : src);
    if (s === '') return [];
    const parts = s.split('\n');
    return parts.map((l, i) => (i < parts.length - 1 ? l + '\n' : l)).filter((l, i) => !(i === parts.length - 1 && l === ''));
  }

  // Accept nbformat's string | string[] and return a single string.
  function joinText(v) {
    if (Array.isArray(v)) return v.join('');
    return v == null ? '' : String(v);
  }

  function outToOutputs(out, execCount) {
    const ec = (typeof execCount === 'number' ? execCount : null);
    const outs = [];
    if (out && out.text) outs.push({ output_type: 'stream', name: 'stdout', text: splitLines(out.text) });
    if (out && out.html) {
      outs.push({ output_type: 'execute_result', execution_count: ec,
                  data: { 'text/html': splitLines(out.html), 'text/plain': splitLines(out.result || '') }, metadata: {} });
    } else if (out && out.result) {
      outs.push({ output_type: 'execute_result', execution_count: ec,
                  data: { 'text/plain': splitLines(out.result) }, metadata: {} });
    }
    for (const img of (out && out.imgs) || []) {
      outs.push({ output_type: 'display_data',
                  data: { 'image/png': String(img).replace(/^data:image\/png;base64,/, '') }, metadata: {} });
    }
    if (out && out.err) outs.push({ output_type: 'error', ename: 'Error', evalue: '', traceback: String(out.err).split('\n') });
    return outs;
  }

  function outputsToOut(outputs) {
    const out = { text: '', err: '', result: '', html: '', imgs: [] };
    for (const o of outputs || []) {
      if (o.output_type === 'stream') {
        out.text += joinText(o.text);
      } else if (o.output_type === 'error') {
        out.err = (o.traceback && o.traceback.length) ? o.traceback.join('\n') : ((o.ename || '') + ': ' + (o.evalue || ''));
      } else if (o.output_type === 'execute_result' || o.output_type === 'display_data') {
        const data = o.data || {};
        if (data['text/html']) out.html = joinText(data['text/html']);
        if (data['text/plain'] && !out.result) out.result = joinText(data['text/plain']);
        if (data['image/png']) out.imgs.push('data:image/png;base64,' + String(joinText(data['image/png'])).replace(/\s+/g, ''));
      }
    }
    return out;
  }

  function toIpynb(cells, env, title) {
    return {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {
        kernelspec: { name: 'python', display_name: 'Python (Pyodide)' },
        language_info: { name: 'python' },
        passmark: { environment: env || 'plain', title: title || '' },
      },
      cells: (cells || []).map((c) => {
        if (c.type === 'markdown') {
          return { cell_type: 'markdown', metadata: {}, source: splitLines(c.source || '') };
        }
        return {
          cell_type: 'code',
          execution_count: (typeof c.execCount === 'number' ? c.execCount : null),
          metadata: {},
          source: splitLines(c.source || ''),
          outputs: outToOutputs(c.out || {}, c.execCount),
        };
      }),
    };
  }

  function fromIpynb(json) {
    if (!json || json.nbformat !== 4 || !Array.isArray(json.cells)) {
      throw new Error('Not a valid .ipynb file');
    }
    const meta = json.metadata || {};
    const al = meta.passmark || {};
    const cells = json.cells.map((c) => {
      const type = c.cell_type === 'markdown' ? 'markdown' : 'code';
      return {
        id: _uid(),
        type,
        source: joinText(c.source),
        out: type === 'code' ? outputsToOut(c.outputs) : { text: '', err: '', result: '', html: '', imgs: [] },
        running: false,
        editing: false,
        collapsed: false,
        execCount: (typeof c.execution_count === 'number' ? c.execution_count : null),
      };
    });
    return { cells, environment: al.environment || 'plain', title: al.title || '' };
  }

  window.AlIpynb = { toIpynb: toIpynb, fromIpynb: fromIpynb };
})();
