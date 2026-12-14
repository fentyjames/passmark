/* Shared element -> DOM rendering for the Presentation Studio.
   Stage is a fixed 960x540 logical-pixel coordinate space. */
(function () {
  const STAGE_W = 960, STAGE_H = 540;

  function applyBox(node, el) {
    const s = node.style;
    s.position = 'absolute';
    s.left = el.x + 'px';
    s.top = el.y + 'px';
    s.width = el.w + 'px';
    s.height = el.h + 'px';
    s.zIndex = String(el.z || 1);
    if (el.rotation) s.transform = `rotate(${el.rotation}deg)`;
  }

  function renderText(el) {
    const d = document.createElement('div');
    d.className = 'st-el st-text';
    applyBox(d, el);
    d.style.fontFamily = el.fontFamily || 'inherit';
    d.style.fontSize = (el.fontSize || 18) + 'px';
    d.style.color = el.color || '#1f2937';
    d.style.fontWeight = el.bold ? '700' : '400';
    d.style.fontStyle = el.italic ? 'italic' : 'normal';
    d.style.textDecoration = el.underline ? 'underline' : 'none';
    d.style.textAlign = el.align || 'left';
    d.style.lineHeight = String(el.lineHeight || 1.25);
    d.style.background = el.fill || 'transparent';
    d.style.overflow = 'hidden';
    d.style.whiteSpace = 'pre-wrap';
    d.style.wordBreak = 'break-word';
    if (el.bullet === 'bullet' || el.bullet === 'number') {
      const tag = el.bullet === 'number' ? 'ol' : 'ul';
      const list = document.createElement(tag);
      list.style.margin = '0'; list.style.paddingLeft = '1.2em';
      (el.text || '').split('\n').forEach(line => {
        const li = document.createElement('li'); li.textContent = line; list.appendChild(li);
      });
      d.appendChild(list);
    } else {
      d.textContent = el.text || '';
    }
    return d;
  }

  function renderShape(el) {
    const d = document.createElement('div');
    d.className = 'st-el st-shape';
    applyBox(d, el);
    const kind = el.shape || 'rect';
    if (kind === 'line') {
      d.style.height = (el.strokeWidth || 2) + 'px';
      d.style.top = (el.y + el.h / 2) + 'px';
      d.style.background = el.stroke || '#1f2937';
    } else {
      d.style.background = el.fill || 'transparent';
      if (el.stroke) d.style.border = `${el.strokeWidth || 1}px solid ${el.stroke}`;
      if (kind === 'ellipse') d.style.borderRadius = '50%';
      else if (el.radius) d.style.borderRadius = el.radius + 'px';
    }
    return d;
  }

  function renderImage(el, assetUrlOf) {
    const d = document.createElement('div');
    d.className = 'st-el st-image';
    applyBox(d, el);
    const url = (assetUrlOf && assetUrlOf(el.assetId)) || el.url || '';
    d.style.backgroundImage = url ? `url("${url}")` : 'none';
    d.style.backgroundSize = el.fit === 'cover' ? 'cover' : 'contain';
    d.style.backgroundPosition = 'center';
    d.style.backgroundRepeat = 'no-repeat';
    if (!url) { d.style.background = '#e5e7eb'; d.textContent = 'Image'; }
    return d;
  }

  function renderElement(el, assetUrlOf) {
    if (el.type === 'text') return renderText(el);
    if (el.type === 'shape') return renderShape(el);
    if (el.type === 'image') return renderImage(el, assetUrlOf);
    const d = document.createElement('div'); applyBox(d, el); return d;
  }

  function paintSlide(stageEl, slide, assetUrlOf) {
    stageEl.innerHTML = '';
    const bg = (slide && slide.background) || {};
    stageEl.style.background =
      (bg.type === 'color' && bg.value) ? bg.value : '#ffffff';
    const els = ((slide && slide.elements) || []).slice()
      .sort((a, b) => (a.z || 0) - (b.z || 0));
    els.forEach(el => stageEl.appendChild(renderElement(el, assetUrlOf)));
  }

  window.StudioRender = { STAGE_W, STAGE_H, renderElement, paintSlide };
})();
