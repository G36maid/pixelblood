(async function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const cfg = await (await fetch('/api/config', { cache: 'no-store' })).json();
  const W = cfg.width, H = cfg.height;
  const canvas = $('canvas');
  canvas.width = W;
  canvas.height = H;
  const stage = $('stage');
  const ctx = canvas.getContext('2d', { alpha: false });

  const bg = [0, 2, 4].map((i) => parseInt(cfg.background.slice(i, i + 2), 16));
  let img = ctx.createImageData(W, H);
  {
    const d = img.data;
    for (let i = 0; i < d.length; i += 4) {
      d[i] = bg[0]; d[i + 1] = bg[1]; d[i + 2] = bg[2]; d[i + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  }
  $('dims').textContent = `${W} × ${H}`;
  $('rate').value = cfg.rate;

  let dirty = false;
  function tick() {
    if (dirty) {
      dirty = false;
      ctx.putImageData(img, 0, 0);
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);

  // ---- view: scale + pan ------------------------------------------------
  const view = { s: 1, ox: 0, oy: 0 };
  function stageSize() { return { w: stage.clientWidth, h: stage.clientHeight }; }
  function clampView() {
    const { w: sw, h: sh } = stageSize();
    const minS = Math.min(sw / W, sh / H);
    view.s = Math.max(minS, Math.min(40, view.s));
    const w = W * view.s, h = H * view.s;
    view.ox = w <= sw ? (sw - w) / 2 : Math.min(0, Math.max(sw - w, view.ox));
    view.oy = h <= sh ? (sh - h) / 2 : Math.min(0, Math.max(sh - h, view.oy));
  }
  function applyView() {
    canvas.style.transform = `translate(${view.ox}px, ${view.oy}px) scale(${view.s})`;
  }
  function fit() {
    const { w: sw, h: sh } = stageSize();
    view.s = Math.min(sw / W, sh / H);
    view.ox = (sw - W * view.s) / 2;
    view.oy = (sh - H * view.s) / 2;
    applyView();
  }
  function zoomAt(factor, clientX, clientY) {
    const r = stage.getBoundingClientRect();
    const x = clientX - r.left, y = clientY - r.top;
    const ns = Math.max(Math.min(stageSize().w / W, stageSize().h / H), Math.min(40, view.s * factor));
    const k = ns / view.s;
    view.ox = x - (x - view.ox) * k;
    view.oy = y - (y - view.oy) * k;
    view.s = ns;
    clampView();
    applyView();
  }
  fit();
  window.addEventListener('resize', () => { clampView(); applyView(); });
  stage.addEventListener('wheel', (e) => {
    e.preventDefault();
    zoomAt(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX, e.clientY);
  }, { passive: false });
  stage.addEventListener('dblclick', fit);
  $('zoom-in').addEventListener('click', () => zoomAt(1.5, stage.getBoundingClientRect().left + stage.clientWidth / 2, stage.getBoundingClientRect().top + stage.clientHeight / 2));
  $('zoom-out').addEventListener('click', () => zoomAt(1 / 1.5, stage.getBoundingClientRect().left + stage.clientWidth / 2, stage.getBoundingClientRect().top + stage.clientHeight / 2));
  $('zoom-fit').addEventListener('click', fit);
  let drag = null;
  stage.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    drag = { x: e.clientX, y: e.clientY, ox: view.ox, oy: view.oy };
    stage.classList.add('dragging');
    stage.setPointerCapture(e.pointerId);
  });
  stage.addEventListener('pointermove', (e) => {
    if (!drag) return;
    view.ox = drag.ox + (e.clientX - drag.x);
    view.oy = drag.oy + (e.clientY - drag.y);
    clampView();
    applyView();
  });
  const endDrag = () => { drag = null; stage.classList.remove('dragging'); };
  stage.addEventListener('pointerup', endDrag);
  stage.addEventListener('pointercancel', endDrag);

  // ---- live feed --------------------------------------------------------
  let es = null;
  function setConn(text, live) {
    const el = $('conn');
    el.textContent = text;
    el.classList.toggle('live', !!live);
  }
  function b64ToBytes(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function applySnapshot(b64) {
    const url = URL.createObjectURL(new Blob([b64ToBytes(b64)], { type: 'image/png' }));
    const im = new Image();
    im.onload = () => {
      const tmp = document.createElement('canvas');
      tmp.width = W; tmp.height = H;
      const tc = tmp.getContext('2d', { alpha: false });
      tc.drawImage(im, 0, 0);
      img = tc.getImageData(0, 0, W, H);
      dirty = true;
      URL.revokeObjectURL(url);
    };
    im.src = url;
  }
  function connect() {
    if (es) es.close();
    es = new EventSource('/api/events');
    es.addEventListener('open', () => setConn('live', true));
    es.addEventListener('error', () => setConn('reconnecting…', false));
    es.addEventListener('snapshot', (e) => applySnapshot(e.data));
    es.addEventListener('px', (e) => {
      const bytes = b64ToBytes(e.data);
      const n = (bytes.length / 6) | 0;
      const d = img.data;
      for (let i = 0; i < n; i++) {
        const o = i * 6;
        const idx = (bytes[o] << 16) | (bytes[o + 1] << 8) | bytes[o + 2];
        const p = idx * 4;
        d[p] = bytes[o + 3]; d[p + 1] = bytes[o + 4]; d[p + 2] = bytes[o + 5]; d[p + 3] = 255;
      }
      dirty = true;
    });
    es.addEventListener('stats', (e) => {
      try {
        const s = JSON.parse(e.data);
        $('pps').textContent = Math.round(s.pixelsPerSecond).toLocaleString();
        $('total').textContent = Number(s.pixelsToday).toLocaleString();
        $('viewers').textContent = s.viewers;
      } catch (_) { /* ignore */ }
    });
    es.addEventListener('reset', () => {
      es.close(); es = null;
      setConn('resetting…', false);
      setTimeout(connect, 100);
    });
  }
  connect();

  // ---- plans ------------------------------------------------------------
  let activePlan = null;
  function esc(text) { return String(text).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
  async function loadPlans() {
    const box = $('plans');
    let data;
    try {
      data = await (await fetch('/api/plans', { cache: 'no-store' })).json();
    } catch (err) {
      box.innerHTML = '<p class="empty">could not load plans</p>';
      return;
    }
    box.innerHTML = '';
    if (!data.plans.length) {
      box.innerHTML = '<p class="empty">No plans yet. Convert an image, GIF or video with <code>python3 -m pplab plan</code> and drop it here.</p>';
      return;
    }
    for (const p of data.plans) {
      const el = document.createElement('div');
      el.className = 'plan' + (p.error ? ' error' : '');
      el.dataset.name = p.name;
      if (p.error) {
        el.innerHTML = `<div class="plan-head"><span class="plan-name">${esc(p.name)}</span></div><div class="plan-meta">invalid plan: ${esc(p.error)}</div>`;
        box.append(el);
        continue;
      }
      const budget = p.budget ? (p.budget.ok ? '<span class="badge ok">fits</span>' : '<span class="badge bad">over budget</span>') : '';
      const dur = p.duration_ms ? (p.duration_ms / 1000).toFixed(2) + 's' : 'static';
      const bits = [
        `${p.frames} frame${p.frames === 1 ? '' : 's'}`, dur,
        `${Number(p.total_pixels).toLocaleString()} px`,
        p.avg_px_per_s ? `avg ${Math.round(p.avg_px_per_s).toLocaleString()} px/s` : null,
        p.peak_frame_px_per_s ? `peak ${Math.round(p.peak_frame_px_per_s).toLocaleString()} px/s` : null,
      ].filter(Boolean);
      const notes = p.budget && p.budget.notes && p.budget.notes.length
        ? `<div class="plan-notes">${p.budget.notes.map(esc).join('<br>')}</div>` : '';
      el.innerHTML = `<div class="plan-head"><span class="plan-name">${esc(p.name)}</span>${budget}</div>`
        + `<div class="plan-meta">${esc(bits.join(' · '))}</div>${notes}`;
      const btn = document.createElement('button');
      btn.className = 'play-btn';
      btn.textContent = 'Play';
      btn.addEventListener('click', () => playPlan(p.name));
      el.append(btn);
      box.append(el);
    }
    refreshStatus();
  }
  async function playPlan(name) {
    const rate = Math.max(0, Number($('rate').value) || 0);
    const res = await fetch('/api/play', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, loop: $('loop').checked, rate }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      alert(data.error || 'play failed');
    }
    refreshStatus();
  }
  async function refreshStatus() {
    try {
      const st = await (await fetch('/api/status', { cache: 'no-store' })).json();
      activePlan = st.playing ? st.name : null;
      document.querySelectorAll('.plan').forEach((el) => {
        const isActive = el.dataset.name === activePlan;
        el.classList.toggle('playing', isActive);
        const b = el.querySelector('.play-btn');
        if (b) b.textContent = isActive ? 'Restart' : 'Play';
      });
      $('nowplaying').textContent = st.playing
        ? `${st.name} · frame ${st.frame}/${st.frames} · pass ${st.passes + 1}${st.loop ? ' · loop' : ''} · rate ${st.rate}`
        : 'idle';
    } catch (_) { /* ignore */ }
  }
  $('stop').addEventListener('click', async () => { await fetch('/api/stop', { method: 'POST' }); refreshStatus(); });
  $('reset').addEventListener('click', async () => { await fetch('/api/reset', { method: 'POST' }); });
  $('upload').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    if (!file.name.endsWith('.pxpl')) { alert('choose a .pxpl plan file'); return; }
    const buf = await file.arrayBuffer();
    const res = await fetch('/api/plan?name=' + encodeURIComponent(file.name), { method: 'POST', body: buf });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) alert(data.error || 'upload failed');
    loadPlans();
  });
  if (cfg.udpIngest) {
    $('udp').innerHTML = `UDP ingest: <code>${esc(cfg.udpIngest)}</code> (7-byte records: x u16le, y u16le, r, g, b)`;
  }
  await loadPlans();
  setInterval(refreshStatus, 500);
})();
