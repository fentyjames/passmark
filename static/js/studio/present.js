/* Present-mode controller. Depends on window.StudioRender + Auth. */
(function () {
  const R = window.StudioRender;

  class Presenter {
    constructor() {
      this.pid = location.pathname.split('/').filter(Boolean)[1];
      this.slides = []; this.assets = {}; this.i = 0;
      this.stage = document.getElementById('pv-stage');
      this.counter = document.getElementById('pv-counter');
      this.root = document.getElementById('pv-root');
    }
    async load() {
      const r = await Auth.apiFetch('/api/v1/presentations/' + this.pid + '/');
      const deck = await r.json();
      this.slides = deck.slides || [];
      this.render(); this.bind();
    }
    render() {
      const s = this.slides[this.i] || { elements: [] };
      R.paintSlide(this.stage, s, id => this.assets[id]);
      if (this.counter) this.counter.textContent =
        (this.i + 1) + ' / ' + this.slides.length;
      this.fit();
    }
    fit() {
      const wrap = this.stage.parentElement;
      const sc = Math.min(wrap.clientWidth / R.STAGE_W,
                          wrap.clientHeight / R.STAGE_H);
      this.stage.style.transform = 'scale(' + sc + ')';
    }
    next() { if (this.i < this.slides.length - 1) { this.i++; this.render(); } }
    prev() { if (this.i > 0) { this.i--; this.render(); } }
    toggleFs() {
      if (!alFsEl()) this.root.requestFullscreen();
      else document.exitFullscreen();
    }
    bind() {
      window.addEventListener('resize', () => this.fit());
      document.addEventListener('fullscreenchange', () => this.fit());
      this.stage.parentElement.addEventListener('click', () => this.next());
      document.addEventListener('keydown', e => {
        if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') { this.next(); e.preventDefault(); }
        else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { this.prev(); e.preventDefault(); }
        else if (e.key === 'f' || e.key === 'F') this.toggleFs();
        else if (e.key === 'Escape' && alFsEl()) document.exitFullscreen();
      });
      let touchX = null;
      this.stage.parentElement.addEventListener('touchstart', e => touchX = e.touches[0].clientX);
      this.stage.parentElement.addEventListener('touchend', e => {
        if (touchX === null) return;
        const dx = e.changedTouches[0].clientX - touchX;
        if (dx < -40) this.next(); else if (dx > 40) this.prev();
        touchX = null;
      });
      const fsBtn = document.getElementById('pv-fs');
      if (fsBtn) fsBtn.addEventListener('click', () => this.toggleFs());
      const nb = document.getElementById('pv-next'); if (nb) nb.addEventListener('click', () => this.next());
      const pb = document.getElementById('pv-prev'); if (pb) pb.addEventListener('click', () => this.prev());
    }
  }
  window.addEventListener('DOMContentLoaded', () => new Presenter().load());
})();
