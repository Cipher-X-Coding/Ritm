/* Ritm voice notes — the client says it instead of typing it; the team hears it with one tap.
   RitmVoice.player(vo, url)            → HTML for a calm play pill (wire with RitmVoice.wire(root) or delegated clicks)
   RitmVoice.recorder(el, {upload, onchange, before}) → {value(): Promise<{id,dur}|null>, busy(), cancel()}
   Everything stays local to the page; nothing here talks to anyone but Ritm itself. */
(function () {
  "use strict";
  const FA = s => String(s).replace(/\d/g, d => "۰۱۲۳۴۵۶۷۸۹"[d]);
  const clock = s => { s = Math.max(0, Math.round(s || 0)); return FA(Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0")); };
  const MAX = 180;
  const css = `
.vn{display:flex;align-items:center;gap:10px;min-height:48px;padding:6px 8px 6px 14px;border-radius:999px;background:color-mix(in srgb,var(--accent) 10%,transparent);
  color:var(--accent);width:100%;max-width:320px;min-width:0;box-sizing:border-box;margin:8px 0 2px;-webkit-tap-highlight-color:transparent}
.vn .vn-b{flex:none;width:36px;height:36px;border-radius:50%;background:var(--accent);color:#fff;display:grid;place-items:center;border:0;cursor:pointer;padding:0}
.vn .vn-b svg{width:16px;height:16px;fill:currentColor}
.vn .vn-w{flex:1;display:flex;align-items:center;gap:2px;height:28px;min-width:48px;width:0;overflow:hidden;cursor:pointer;direction:ltr;transform:scaleX(-1)}
.vn .vn-w i{flex:1;min-width:2px;max-width:4px;border-radius:2px;background:currentColor;opacity:.28;transition:opacity .15s}
.vn .vn-w i.on{opacity:1}
.vn .vn-t{flex:none;font-size:13px;font-weight:700;font-variant-numeric:tabular-nums;min-width:34px;text-align:center}
.vn.err{background:var(--line-2,rgba(0,0,0,.05));color:var(--muted)}
.vr{margin:4px 0 2px}
.vr-go{width:100%;min-height:56px;border-radius:16px;border:1.5px dashed color-mix(in srgb,var(--accent) 45%,transparent);background:color-mix(in srgb,var(--accent) 6%,transparent);
  color:var(--accent);font:inherit;font-weight:700;font-size:16px;display:flex;align-items:center;justify-content:center;gap:10px;cursor:pointer;transition:transform .15s,background .2s}
.vr-go:active{transform:scale(.98)}
.vr-go svg{width:22px;height:22px}
.vr-go small{font-weight:500;font-size:13px;color:var(--muted)}
.vr-on{display:flex;align-items:center;gap:12px;min-height:56px;padding:8px 10px 8px 14px;border-radius:16px;background:color-mix(in srgb,var(--red,#e5342b) 10%,transparent);color:var(--red,#e5342b)}
.vr-stop{flex:none;width:42px;height:42px;border-radius:50%;border:0;background:var(--red,#e5342b);color:#fff;display:grid;place-items:center;cursor:pointer;box-shadow:0 0 0 0 color-mix(in srgb,var(--red,#e5342b) 40%,transparent);animation:vrPulse 1.6s infinite}
.vr-stop i{width:14px;height:14px;border-radius:3px;background:#fff}
@keyframes vrPulse{0%{box-shadow:0 0 0 0 color-mix(in srgb,var(--red,#e5342b) 45%,transparent)}70%{box-shadow:0 0 0 12px transparent}100%{box-shadow:0 0 0 0 transparent}}
.vr-lv{flex:1;display:flex;align-items:center;gap:3px;height:32px;direction:ltr}
.vr-lv i{flex:1;max-width:5px;min-width:2px;height:12%;border-radius:3px;background:currentColor;transition:height .08s}
.vr-tm{flex:none;font-weight:800;font-size:15px;font-variant-numeric:tabular-nums}
.vr-tm.late{color:var(--orange,#c46a00)}
.vr-hint{font-size:12.5px;color:var(--muted);margin:6px 4px 0}
.vr-done{display:flex;align-items:center;gap:6px;flex-wrap:nowrap}
.vr-done .vn{margin:0;flex:1;min-width:0}
.vr-done .vn .vn-w{min-width:40px}
.vr-x[data-vr="del"]{width:40px;padding:0;flex:none}
.vr-x{flex:none;height:40px;padding:0 12px;border-radius:999px;border:0;background:var(--line-2,rgba(0,0,0,.05));color:var(--ink-2,#424245);font:inherit;font-size:13.5px;font-weight:600;cursor:pointer}
.vr-up{font-size:12.5px;color:var(--muted);margin:6px 4px 0;min-height:18px}
.vr-err{font-size:13.5px;line-height:1.8;color:var(--ink-2,#424245);background:var(--line-2,rgba(0,0,0,.05));border-radius:14px;padding:10px 14px;margin-top:8px}
@media (prefers-reduced-motion:reduce){.vr-stop{animation:none}}`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  /* ---------------- player ---------------- */
  const PLAY = '<svg viewBox="0 0 16 16"><path d="M4 2.5v11l9-5.5z"/></svg>', PAUSE = '<svg viewBox="0 0 16 16"><path d="M3.5 2h3v12h-3zM9.5 2h3v12h-3z"/></svg>';
  function bars(seed, n) {
    let h = 0; for (const c of String(seed || "x")) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    let out = ""; for (let i = 0; i < n; i++) { h = (h * 1103515245 + 12345) >>> 0; const v = 25 + (h >>> 16) % 75; out += `<i style="height:${v}%"></i>`; }
    return out;
  }
  function esc(s) { return String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c])); }
  function player(vo, url) {
    if (!vo || !url) return "";
    return `<div class="vn" data-vn="${esc(url)}" data-dur="${+vo.dur || 0}" role="group" aria-label="پیام صوتی ${clock(vo.dur)}">
      <button type="button" class="vn-b" aria-label="پخش پیام صوتی">${PLAY}</button><span class="vn-w" aria-hidden="true">${bars(vo.id || url, 28)}</span><span class="vn-t">${clock(vo.dur)}</span></div>`;
  }
  let playing = null, RATE = 1;
  try { RATE = +localStorage.getItem("ritm-vn-rate") || 1; } catch (_) {}
  const tell = (el, type) => { try { el.dispatchEvent(new CustomEvent(type, {bubbles: true})); } catch (_) {} };
  function stopPlaying() { if (playing) { const p = playing; try { p.a.pause(); } catch (_) {} p.el.querySelector(".vn-b").innerHTML = PLAY; p.el.classList.remove("vn-on"); playing = null; tell(p.el, "vn-stop"); } }
  function setRate(r) { RATE = r; try { localStorage.setItem("ritm-vn-rate", String(r)); } catch (_) {} if (playing) playing.a.playbackRate = r; return r; }
  function paint(el, a) {
    const dur = a.duration && isFinite(a.duration) ? a.duration : +el.dataset.dur || 1;
    const k = Math.min(1, (a.currentTime || 0) / dur), bs = el.querySelectorAll(".vn-w i");
    bs.forEach((b, i) => b.classList.toggle("on", i < Math.round(k * bs.length)));
    el.querySelector(".vn-t").textContent = clock(a.paused && !a.currentTime ? dur : Math.max(0, dur - a.currentTime));
  }
  function toggle(el, seekK) {
    let a = el._a;
    if (!a) {
      a = el._a = new Audio(); a.preload = "auto"; a.src = el.dataset.vn;
      a.addEventListener("timeupdate", () => paint(el, a));
      a.addEventListener("ended", () => { el.querySelector(".vn-b").innerHTML = PLAY; el.classList.remove("vn-on"); a.currentTime = 0; paint(el, a); if (playing && playing.a === a) playing = null; tell(el, "vn-end"); });
      a.addEventListener("error", () => { el.classList.add("err"); el.querySelector(".vn-t").textContent = "پخش نشد"; if (playing && playing.a === a) playing = null; });
    }
    if (seekK != null && a.duration && isFinite(a.duration)) { a.currentTime = seekK * a.duration; paint(el, a); if (!a.paused) return; }
    if (playing && playing.a === a && !a.paused) { stopPlaying(); return; }
    stopPlaying();
    a.playbackRate = RATE;
    a.play().then(() => { playing = {a, el}; el.querySelector(".vn-b").innerHTML = PAUSE; el.classList.add("vn-on"); a.playbackRate = RATE; tell(el, "vn-play"); }).catch(() => { el.classList.add("err"); el.querySelector(".vn-t").textContent = "پخش نشد"; });
  }
  document.addEventListener("click", ev => {
    const el = ev.target.closest && ev.target.closest(".vn[data-vn]");
    if (!el) return;
    ev.stopPropagation(); ev.preventDefault();
    const w = ev.target.closest(".vn-w");
    if (w) { const r = w.getBoundingClientRect(); const k = Math.min(1, Math.max(0, (r.right - ev.clientX) / r.width)); return toggle(el, k); }   /* mirrored: fills right→left */
    toggle(el);
  }, true);

  /* ---------------- recorder (client page) ---------------- */
  const MIC = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
  const live = new Set();
  function pickMime() {
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return "";
    return ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"].find(m => { try { return MediaRecorder.isTypeSupported(m); } catch (_) { return false; } }) || "";
  }
  /* The mic like a voice memo, not a phone call. Echo cancelling + noise suppression put phones on the narrow call path
     (Android VOICE_COMMUNICATION, iOS voice processing): that is the "broken microphone" sound. Nothing plays while
     someone records a note, so there is no echo to cancel. Auto gain pushed the first second into clipping. */
  const MIC_C = {echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1, sampleRate: {ideal: 48000}};
  async function mic() {
    const g = c => navigator.mediaDevices.getUserMedia({audio: c});
    try { return await g(MIC_C); }
    catch (e) {
      if (!e || (e.name !== "OverconstrainedError" && e.name !== "TypeError")) throw e;
      try { return await g({echoCancellation: false, noiseSuppression: false, autoGainControl: false}); } catch (_) { return g(true); }
    }
  }
  /* Opus 64 kbps mono is clear speech (32 was thin); Safari records AAC, which needs more to not sound metallic */
  const recOpts = mime => ({...(mime ? {mimeType: mime} : {}), audioBitsPerSecond: /mp4|aac/.test(mime || "") ? 96000 : 64000});
  /* the level bars' audio engine at the microphone's own rate: a mismatched one garbles iPhone recordings */
  function meterCtx(stream) {
    const A = window.AudioContext || window.webkitAudioContext, t = stream.getAudioTracks()[0];
    const sr = t && t.getSettings ? t.getSettings().sampleRate : 0;
    try { return sr ? new A({sampleRate: sr}) : new A(); } catch (_) { return new A(); }
  }
  function recorder(el, opt) {
    opt = opt || {};
    let state = "idle", stream = null, mr = null, chunks = [], t0 = 0, timer = 0, raf = 0, ac = null, result = null, uploading = null, localUrl = "", dur = 0;
    const me = {
      value: async () => { if (state === "rec") await stop(); if (uploading) { try { await uploading; } catch (_) { return Promise.reject(new Error("صدا فرستاده نشد؛ اینترنت رو بررسی کنین و دوباره بفرستین.")); } } return result; },
      busy: () => state === "rec",
      cancel: () => { if (state === "rec") { stopped = true; try { mr.stop(); } catch (_) {} } cleanup(); },
    };
    let stopped = false;
    function idle(msg) {
      state = "idle";
      el.innerHTML = `<div class="vr"><button type="button" class="vr-go">${MIC}<span>با صدا بگین</span></button>${msg ? `<div class="vr-err">${msg}</div>` : `<div class="vr-hint">راحت‌تره؟ دکمه رو بزنین و حرف بزنین؛ تا ۳ دقیقه.</div>`}</div>`;
      el.querySelector(".vr-go").onclick = start;
    }
    function cleanup() {
      cancelAnimationFrame(raf); clearInterval(timer);
      if (stream) stream.getTracks().forEach(t => t.stop()); stream = null;
      if (ac) { try { ac.close(); } catch (_) {} ac = null; }
      live.delete(me);
    }
    async function start() {
      const mime = pickMime();
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder)
        return idle("ضبط صدا در این مرورگر ممکن نیست. لینک رو در Chrome یا Safari باز کنین، یا همین پایین بنویسین.");
      try {
        stream = await mic();
      } catch (e) {
        const denied = e && (e.name === "NotAllowedError" || e.name === "SecurityError");
        return idle(denied ? "اجازه میکروفون داده نشد. از تنظیمات مرورگر برای این صفحه اجازه میکروفون بدین، یا همین پایین بنویسین."
                           : "میکروفون پیدا نشد. اگه این صفحه داخل تلگرام بازه، اون رو در مرورگر باز کنین، یا همین پایین بنویسین.");
      }
      if (opt.before) try { opt.before(); } catch (_) {}
      chunks = []; stopped = false; result = null; uploading = null;
      try { mr = new MediaRecorder(stream, recOpts(mime)); }
      catch (_) { mr = new MediaRecorder(stream); }
      mr.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
      mr.start(1000); t0 = Date.now(); state = "rec"; live.add(me);
      el.innerHTML = `<div class="vr"><div class="vr-on"><button type="button" class="vr-stop" aria-label="پایان ضبط"><i></i></button>
        <span class="vr-lv" aria-hidden="true">${"<i></i>".repeat(22)}</span><span class="vr-tm" aria-live="off">${clock(0)}</span></div>
        <div class="vr-hint">حرف بزنین؛ تموم شد، دکمه قرمز رو بزنین.</div></div>`;
      el.querySelector(".vr-stop").onclick = () => stop();
      try { navigator.vibrate && navigator.vibrate(10); } catch (_) {}
      const tm = el.querySelector(".vr-tm");
      timer = setInterval(() => { const s = (Date.now() - t0) / 1000; tm.textContent = clock(s); tm.classList.toggle("late", s > MAX - 15); if (s >= MAX) stop(); }, 250);
      try {     // the bars move with the voice: proof it is listening
        ac = meterCtx(stream); const src = ac.createMediaStreamSource(stream), an = ac.createAnalyser();
        an.fftSize = 64; src.connect(an); const buf = new Uint8Array(an.frequencyBinCount), lv = [...el.querySelectorAll(".vr-lv i")], hist = new Array(lv.length).fill(0.12);
        let last = 0;
        const step = t => { raf = requestAnimationFrame(step); if (t - last < 70) return; last = t; an.getByteTimeDomainData(buf);
          let pk = 0; for (const v of buf) pk = Math.max(pk, Math.abs(v - 128)); hist.push(Math.min(1, 0.12 + pk / 70)); hist.shift();
          lv.forEach((b, i) => b.style.height = Math.round(hist[i] * 100) + "%"); };
        raf = requestAnimationFrame(step);
      } catch (_) {}
    }
    function stop() {
      if (state !== "rec") return Promise.resolve();
      return new Promise(res => {
        mr.onstop = () => {
          dur = Math.min(MAX, (Date.now() - t0) / 1000); cleanup();
          if (stopped) { idle(); return res(); }
          const blob = new Blob(chunks, {type: mr.mimeType || "audio/webm"});
          if (dur < 1 || blob.size < 600) { idle("خیلی کوتاه بود؛ دوباره بزنین و حرف بزنین."); return res(); }
          done(blob); res();
        };
        try { mr.stop(); } catch (_) { cleanup(); idle(); res(); }
      });
    }
    function done(blob) {
      state = "done";
      if (localUrl) URL.revokeObjectURL(localUrl);
      localUrl = URL.createObjectURL(blob);
      el.innerHTML = `<div class="vr"><div class="vr-done">${player({id: localUrl, dur}, localUrl)}
        <button type="button" class="vr-x" data-vr="again">دوباره</button><button type="button" class="vr-x" data-vr="del" aria-label="حذف صدا">✕</button></div>
        <div class="vr-up">در حال آماده‌سازی…</div></div>`;
      el.querySelector('[data-vr="again"]').onclick = () => { stopPlaying(); result = null; uploading = null; start(); };
      el.querySelector('[data-vr="del"]').onclick = () => { stopPlaying(); result = null; uploading = null; idle(); opt.onchange && opt.onchange(null); };
      const mine = uploading = opt.upload(blob, dur).then(r => {
        if (uploading !== mine) return;
        result = r; const u = el.querySelector(".vr-up"); if (u) u.textContent = "✓ صدا آماده‌ست";
        opt.onchange && opt.onchange(r);
      }).catch(e => {
        if (uploading !== mine) return;
        const u = el.querySelector(".vr-up"); if (u) u.innerHTML = `${esc(e.message || "فرستاده نشد")} <button type="button" class="vr-x" data-vr="retry" style="height:30px">دوباره بفرست</button>`;
        const b = el.querySelector('[data-vr="retry"]'); if (b) b.onclick = () => done(blob);
        throw e;
      });
      uploading.catch(() => {});
    }
    idle();
    return me;
  }
  window.RitmVoice = {player, recorder, clock, mic, recOpts, meterCtx, cancelAll: () => { [...live].forEach(r => r.cancel()); stopPlaying(); }, stop: stopPlaying,
    play: el => { if (!playing || playing.el !== el) toggle(el); }, toggle: el => toggle(el), setRate, rate: () => RATE, current: () => playing && playing.el,
    progress: () => playing ? {t: playing.a.currentTime, d: playing.a.duration} : null};
})();
