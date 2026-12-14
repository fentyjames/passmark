/* ════════════════════════════════════════════════════════════════
   AlVoiceBar — shared voice controller for the chat composer.

   One small engine behind the dark "recording" bar used by every AI
   chat surface (pop-out window, /ai-tutor/ page, context panel) and a
   set of capability/error helpers shared with the peer chat recorder.

   AI Tutor dictation (permission-gated speech-to-text):

     const sess = AlVoiceBar.start(waveEl, {
       onReady()              // mic granted, recording has begun
       onTick(seconds)        // called every second (and once with 0)
       onTranscript(text)     // interim/!final transcript updates
       onEnd(reason, text)    // 'confirm' | 'cancel' | 'auto'
       onError(kind)          // 'unsupported'|'insecure'|'denied'|'nodevice'|'generic'
       lang                   // BCP-47, default 'en-US'
     });
     sess.confirm();  // user tapped ✓  → onEnd('confirm', transcript)
     sess.cancel();   // user tapped ✕  → onEnd('cancel', transcript)

   Contract: a permission/capability failure *before* recording starts
   fires onError(kind) only (never onEnd). A user cancel/confirm — even
   while the permission prompt is still open — fires onEnd. So callers
   reset their state in BOTH onError and onEnd.

   start() now requests a real microphone via getUserMedia (the explicit,
   catchable permission prompt) and drives a true AnalyserNode level meter
   off that stream, while Web Speech produces the transcript. The stream
   is fully stopped on end, so the OS "mic in use" indicator clears.

   Capability/error helpers (also used by the peer /chat/ MediaRecorder):
     AlVoiceBar.secure        — secure context (https / localhost)
     AlVoiceBar.canRecord     — secure + getUserMedia + MediaRecorder
     AlVoiceBar.classifyError(err) → kind
     AlVoiceBar.errorText(kind[, {media:'mic'|'av'}]) → message string
════════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  const SRClass = window.SpeechRecognition || window.webkitSpeechRecognition;
  const reduceMotion = window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function classifyError(err) {
    const n = (err && err.name) || '';
    if (n === 'NotAllowedError' || n === 'SecurityError' || n === 'PermissionDeniedError') return 'denied';
    if (n === 'NotFoundError' || n === 'DevicesNotFoundError' || n === 'OverconstrainedError') return 'nodevice';
    return 'generic';
  }

  const MESSAGES = {
    unsupported: "Voice input isn't supported in this browser — please type your message.",
    insecure: 'Voice input needs a secure (HTTPS) connection.',
    denied: 'Microphone access is blocked. Allow it in your browser settings, then try again.',
    nodevice: 'No microphone found. Please type your message instead.',
    generic: "Couldn't start recording. Please try again or type your message.",
  };
  function errorText(kind, o) {
    o = o || {};
    if (o.media === 'av') {
      if (kind === 'denied') return 'Microphone/camera access is blocked. Allow it in your browser settings, then try again.';
      if (kind === 'nodevice') return 'No microphone or camera found. Please type your message instead.';
    }
    return MESSAGES[kind] || MESSAGES.generic;
  }

  function secureContext() { return !!window.isSecureContext; }
  function hasGUM() {
    return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  }
  function canRecord() {
    return !!(secureContext() && hasGUM() && window.MediaRecorder);
  }

  function noopSession() {
    return {
      get seconds() { return 0; },
      get transcript() { return ''; },
      confirm: function () {}, cancel: function () {}, stop: function () {},
    };
  }

  function start(waveEl, opts) {
    opts = opts || {};

    // ── capability gates (fire onError only, no bar) ─────────────
    if (!SRClass) { if (opts.onError) opts.onError('unsupported'); return noopSession(); }
    if (!secureContext()) { if (opts.onError) opts.onError('insecure'); return noopSession(); }
    if (!hasGUM()) { if (opts.onError) opts.onError('unsupported'); return noopSession(); }

    const bars = waveEl ? Array.prototype.slice.call(waveEl.querySelectorAll('i')) : [];
    const N = bars.length;

    let raf = null, timer = null, seconds = 0;
    let done = false, started = false, errored = false;
    let energy = 0.4, transcript = '', rec = null;
    let audioCtx = null, analyser = null, data = null, srcNode = null, stream = null, live = false;

    function frame() {
      if (live && analyser) {
        analyser.getByteFrequencyData(data);
        for (let i = 0; i < N; i++) {
          const v = data[i % data.length] / 255;
          bars[i].style.setProperty('--h', (3 + Math.pow(v, 0.85) * 26).toFixed(1) + 'px');
        }
      } else {
        const t = performance.now() / 1000;
        energy += (0.30 - energy) * 0.05;                 // ease back to a calm idle level
        for (let i = 0; i < N; i++) {
          const w = (Math.sin(t * 8 + i * 0.50) + Math.sin(t * 3.1 + i * 0.27)) / 2; // -1..1
          bars[i].style.setProperty('--h', (3 + (0.5 + 0.5 * w) * energy * 26).toFixed(1) + 'px');
        }
      }
      raf = requestAnimationFrame(frame);
    }

    function startRecognition() {
      try {
        rec = new SRClass();
        rec.lang = opts.lang || 'en-US';
        rec.interimResults = true;
        rec.continuous = true;
        rec.onresult = function (e) {
          energy = 1;                                   // surge the synthesised fallback on speech
          let txt = '';
          for (let i = 0; i < e.results.length; i++) txt += e.results[i][0].transcript;
          transcript = txt;
          if (opts.onTranscript) opts.onTranscript(txt);
        };
        rec.onerror = function () { errored = true; };
        rec.onend = function () {
          if (done) return;
          if (errored) { finish('auto'); return; }
          // Keep listening across natural pauses until the user acts.
          try { rec.start(); } catch (_) { finish('auto'); }
        };
        rec.start();
      } catch (_) { rec = null; }
    }

    // ── permission gate → real meter + recognition ───────────────
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (s) {
      if (done) { s.getTracks().forEach(function (t) { t.stop(); }); return; } // cancelled while prompting
      stream = s;
      started = true;

      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) {
        try {
          audioCtx = new AC();
          srcNode = audioCtx.createMediaStreamSource(stream);
          analyser = audioCtx.createAnalyser();
          analyser.fftSize = 128;
          analyser.smoothingTimeConstant = 0.8;
          srcNode.connect(analyser);
          data = new Uint8Array(analyser.frequencyBinCount);
          live = true;
        } catch (_) { live = false; }
      }

      timer = setInterval(function () { seconds++; if (opts.onTick) opts.onTick(seconds); }, 1000);
      if (opts.onTick) opts.onTick(0);
      if (N) { if (reduceMotion) { bars.forEach(function (b) { b.style.setProperty('--h', '12px'); }); } else { frame(); } }

      startRecognition();
      if (opts.onReady) opts.onReady();
    }).catch(function (err) {
      if (done) return;
      done = true;
      if (opts.onError) opts.onError(classifyError(err));
    });

    function cleanup() {
      if (raf) { cancelAnimationFrame(raf); raf = null; }
      if (timer) { clearInterval(timer); timer = null; }
      if (audioCtx) { try { audioCtx.close(); } catch (_) {} audioCtx = null; }
      analyser = null; data = null; srcNode = null;
      if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
      bars.forEach(function (b) { b.style.setProperty('--h', '3px'); });
    }

    function finish(reason) {
      if (done) return;
      done = true;                                       // also aborts a still-pending getUserMedia
      try { if (rec) rec.stop(); } catch (_) {}
      cleanup();
      if (opts.onEnd) opts.onEnd(reason, (transcript || '').trim());
    }

    return {
      get seconds() { return seconds; },
      get transcript() { return (transcript || '').trim(); },
      confirm: function () { finish('confirm'); },
      cancel: function () { finish('cancel'); },
      stop: function () { finish('auto'); },
    };
  }

  /* Waveform-only visualiser — no speech recognition. Used where real
     audio is recorded elsewhere (e.g. the /chat/ voice message recorder):
     pass the live MediaStream for a true level meter, else it simulates. */
  function visualize(waveEl, opts) {
    opts = opts || {};
    const bars = waveEl ? Array.prototype.slice.call(waveEl.querySelectorAll('i')) : [];
    const N = bars.length;
    let raf = null, audioCtx = null, analyser = null, data = null, srcNode = null;
    let live = false, energy = 0.45;

    const AC = window.AudioContext || window.webkitAudioContext;
    if (opts.stream && AC) {
      try {
        audioCtx = new AC();
        srcNode = audioCtx.createMediaStreamSource(opts.stream);
        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 128;
        analyser.smoothingTimeConstant = 0.8;
        srcNode.connect(analyser);
        data = new Uint8Array(analyser.frequencyBinCount);
        live = true;
      } catch (_) { live = false; }
    }

    function frame() {
      if (live && analyser) {
        analyser.getByteFrequencyData(data);
        for (let i = 0; i < N; i++) {
          const v = data[i % data.length] / 255;
          bars[i].style.setProperty('--h', (3 + Math.pow(v, 0.85) * 26).toFixed(1) + 'px');
        }
      } else {
        const t = performance.now() / 1000;
        energy += (0.55 - energy) * 0.04;
        for (let i = 0; i < N; i++) {
          const w = (Math.sin(t * 8 + i * 0.50) + Math.sin(t * 3.1 + i * 0.27)) / 2;
          bars[i].style.setProperty('--h', (3 + (0.5 + 0.5 * w) * energy * 26).toFixed(1) + 'px');
        }
      }
      raf = requestAnimationFrame(frame);
    }
    if (N) { if (reduceMotion) bars.forEach(function (b) { b.style.setProperty('--h', '12px'); }); else frame(); }

    return {
      stop: function () {
        if (raf) { cancelAnimationFrame(raf); raf = null; }
        if (audioCtx) { try { audioCtx.close(); } catch (_) {} audioCtx = null; }
        analyser = null;
        bars.forEach(function (b) { b.style.setProperty('--h', '3px'); });
      },
    };
  }

  window.AlVoiceBar = {
    get supported() { return !!SRClass; },
    get secure() { return secureContext(); },
    get canRecord() { return canRecord(); },
    start: start,
    visualize: visualize,
    classifyError: classifyError,
    errorText: errorText,
    fmt: function (s) {
      s = Math.max(0, s | 0);
      return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
    },
  };
})();
