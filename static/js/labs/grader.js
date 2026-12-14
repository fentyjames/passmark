/* grader.js — pure autograder helpers for Code Labs checkpoints. No kernel, no DOM. */
(function () {
  function normalizeOutput(s) {
    if (s == null) return '';
    return String(s)
      .replace(/\r\n/g, '\n')
      .replace(/\r/g, '\n')
      .split('\n')
      .map(function (line) { return line.replace(/\s+$/, ''); })  // strip trailing ws per line
      .join('\n')
      .replace(/\n+$/, '');                                       // drop trailing blank line(s)
  }

  function compareOutput(actual, expected, match) {
    var a = normalizeOutput(actual);
    var e = normalizeOutput(expected);
    if (match === 'contains') return a.indexOf(e) !== -1;
    return a === e;   // 'exact' (default)
  }

  function maxPoints(cp) {
    var n = parseInt(cp && cp.points, 10);
    return (isFinite(n) && n >= 1) ? n : 1;
  }

  function isValidCheckpoint(cp) {
    if (!cp || (cp.kind !== 'assert' && cp.kind !== 'output')) return false;
    if (cp.kind === 'assert') return !!(cp.test && String(cp.test).trim());
    return !!(cp.expected != null && String(cp.expected).trim() !== '');  // output
  }

  // Pure grader for OUTPUT checkpoints. cell.out carries result/text/err.
  function gradeOutput(cell, cp) {
    var max = maxPoints(cp);
    var out = (cell && cell.out) ? cell.out : {};
    if (out.err) {
      return { status: 'fail', points: 0, max: max, message: (cp.hint ? cp.hint + '\n' : '') + out.err };
    }
    var actual = (out.result && out.result.length) ? out.result : (out.text || '');
    var ok = compareOutput(actual, cp.expected, cp.match || 'exact');
    if (ok) return { status: 'pass', points: max, max: max, message: '' };
    var got = normalizeOutput(actual).slice(0, 120);
    var want = normalizeOutput(cp.expected).slice(0, 120);
    return {
      status: 'fail', points: 0, max: max,
      message: (cp.hint ? cp.hint + '\n' : '') + 'Expected: ' + want + '\nGot: ' + got,
    };
  }

  function summarize(cells) {
    var passed = 0, total = 0, earned = 0, possible = 0;
    (cells || []).forEach(function (c) {
      if (!isValidCheckpoint(c.checkpoint)) return;
      var max = maxPoints(c.checkpoint);
      total += 1; possible += max;
      var chk = c.out && c.out.check;
      if (chk && chk.status === 'pass') { passed += 1; earned += max; }
    });
    return { passed: passed, total: total, earned: earned, possible: possible };
  }

  window.AlGrader = {
    normalizeOutput: normalizeOutput,
    compareOutput: compareOutput,
    maxPoints: maxPoints,
    isValidCheckpoint: isValidCheckpoint,
    gradeOutput: gradeOutput,
    summarize: summarize,
  };
})();
