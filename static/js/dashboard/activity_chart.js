/* Shared 30-day activity bar chart, used by /teach/ and /courses/<slug>/analytics/.
   Pure function: takes the activity array + i18n strings, returns an SVG string.
   Data is programmer-generated numerics/ISO dates only -- safe to render via x-html. */
window.buildActivityChartSvg = function(activity, i18n) {
  i18n = i18n || {};
  const apiMap = {};
  for (const row of (activity || [])) {
    apiMap[row.date] = row.completions;
  }
  const bars = [];
  const now = new Date();
  for (let i = 29; i >= 0; i--) {
    const d = new Date(now);
    d.setDate(d.getDate() - i);
    const key = d.toISOString().slice(0, 10);
    bars.push({ date: key, count: apiMap[key] || 0 });
  }
  const maxVal = Math.max(1, ...bars.map(b => b.count));
  const withHeight = bars.map(b => ({
    date: b.date, count: b.count, height: Math.round((b.count / maxVal) * 100),
  }));

  const aria = i18n.chartAria || 'Activity chart';
  const bw = 600 / withHeight.length;
  const rects = withHeight.map((b, i) => {
    const label = b.date + ': ' + interpolate(ngettext('%(n)s completion', '%(n)s completions', b.count), {n: b.count}, true);
    return '<rect x="' + (i * bw) + '" y="' + (120 - b.height) + '" width="' + Math.max(1, bw - 2) +
           '" height="' + b.height + '" fill="#1d4ed8" opacity="0.85" rx="2"><title>' + label + '</title></rect>';
  }).join('');
  return '<svg viewBox="0 0 600 120" class="w-full" role="img" style="min-width:300px;height:120px" aria-label="' + aria + '">' + rects + '</svg>';
};
