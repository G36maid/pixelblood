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
  function zoomCenter(factor) {
    const r = stage.getBoundingClientRect();
    zoomAt(factor, r.left + stage.clientWidth / 2, r.top + stage.clientHeight / 2);
  }
  fit();
  window.addEventListener('resize', () => { clampView(); applyView(); });
  stage.addEventListener('wheel', (e) => { e.preventDefault(); zoomAt(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX, e.clientY); }, { passive: false });
  stage.addEventListener('dblclick', fit);
  $('zoom-in').addEventListener('click', () => zoomCenter(1.5));
  $('zoom-out').addEventListener('click', () => zoomCenter(1 / 1.5));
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

  // ---- live feed: raw snapshot + diff polling ---------------------------
  let since = 0;
  let polling = false;
  let snapshotBusy = false;
  let pollTimer = 0;
  function setConn(text, live) {
    const el = $('conn');
    el.textContent = text;
    el.classList.toggle('live', !!live);
  }
  function readU64LE(dv, offset) {
    const lo = dv.getUint32(offset, true);
    const hi = dv.getUint32(offset + 4, true);
    return hi * 4294967296 + lo;
  }
  function applySnapshotBuffer(buf) {
    const dv = new DataView(buf, 0, 8);
    const seq = readU64LE(dv, 0);
    const rgb = new Uint8Array(buf, 8, W * H * 3);
    const d = img.data;
    for (let i = 0, p = 0, q = 0; i < W * H; i++, p += 4, q += 3) {
      d[p] = rgb[q]; d[p + 1] = rgb[q + 1]; d[p + 2] = rgb[q + 2]; d[p + 3] = 255;
    }
    since = seq;
    dirty = true;
  }
  async function refreshSnapshot() {
    if (snapshotBusy) return;
    snapshotBusy = true;
    try {
      const res = await fetch('/api/canvas.rgb', { cache: 'no-store' });
      if (!res.ok) throw new Error('snapshot HTTP ' + res.status);
      applySnapshotBuffer(await res.arrayBuffer());
      setConn('live', true);
    } catch (err) {
      setConn('offline', false);
    } finally {
      snapshotBusy = false;
    }
  }
  async function pollDiffs() {
    if (polling) return;
    polling = true;
    try {
      const res = await fetch('/api/diffs?since=' + since, { cache: 'no-store' });
      if (!res.ok) throw new Error('diff HTTP ' + res.status);
      const buf = await res.arrayBuffer();
      if (buf.byteLength >= 9) {
        const dv = new DataView(buf, 0, 9);
        const status = dv.getUint8(0);
        const seq = readU64LE(dv, 1);
        if (status === 1) {
          polling = false;
          await refreshSnapshot();
        } else {
          const bytes = new Uint8Array(buf, 9);
          const n = (bytes.length / 6) | 0;
          const d = img.data;
          for (let i = 0; i < n; i++) {
            const o = i * 6;
            const idx = (bytes[o] << 16) | (bytes[o + 1] << 8) | bytes[o + 2];
            const p = idx * 4;
            d[p] = bytes[o + 3]; d[p + 1] = bytes[o + 4]; d[p + 2] = bytes[o + 5]; d[p + 3] = 255;
          }
          if (n > 0) dirty = true;
          since = seq;
          setConn('live', true);
        }
      }
    } catch (err) {
      setConn('offline', false);
    } finally {
      polling = false;
      pollTimer = setTimeout(pollDiffs, 80);
    }
  }
  await refreshSnapshot();
  pollTimer = setTimeout(pollDiffs, 80);

  async function pollStats() {
    try {
      const s = await (await fetch('/api/stats', { cache: 'no-store' })).json();
      $('pps').textContent = Math.round(s.pixels_per_second).toLocaleString();
      $('total').textContent = Number(s.pixels_today).toLocaleString();
      $('viewers').textContent = s.viewers;
    } catch (_) { /* ignore */ }
    setTimeout(pollStats, 1000);
  }
  pollStats();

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
      box.innerHTML = '<p class="empty">No plans yet. Convert an image, GIF or video with <code>./bin/pplab plan</code> and drop it here.</p>';
      return;
    }
    for (const p of data.plans) {
      const el = document.createElement('div');
      el.className = 'plan';
      el.dataset.name = p.name;
      const badge = p.budget_ok ? '<span class="badge ok">fits</span>' : '<span class="badge bad">over budget</span>';
      const dur = p.duration_ms ? (p.duration_ms / 1000).toFixed(2) + 's' : 'static';
      const bits = [
        `${p.frames} frame${p.frames === 1 ? '' : 's'}`, dur,
        `${Number(p.total_pixels).toLocaleString()} px`,
        p.avg_px_per_s ? `avg ${Math.round(p.avg_px_per_s).toLocaleString()} px/s` : null,
        p.peak_frame_px_per_s ? `peak ${Math.round(p.peak_frame_px_per_s).toLocaleString()} px/s` : null,
      ].filter(Boolean);
      const notes = [];
      if (p.peak_over || p.avg_over) notes.push(`over budget: limit ${Number(p.peak_limit).toLocaleString()} px/s`);
      if (p.first_over_burst) notes.push('first frame exceeds burst; initial paint will be paced');
      const noteHtml = notes.length ? `<div class="plan-notes">${notes.map(esc).join('<br>')}</div>` : '';
      el.innerHTML = `<div class="plan-head"><span class="plan-name">${esc(p.name)}</span>${badge}</div>`
        + `<div class="plan-meta">${esc(bits.join(' · '))}</div>${noteHtml}`;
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
    const loop = $('loop').checked ? 1 : 0;
    const res = await fetch(`/api/play?name=${encodeURIComponent(name)}&loop=${loop}&rate=${rate}`, { method: 'POST' });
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
        ? `${st.name} · frame ${st.frame}/${st.frames} · pass ${st.passes + 1}${st.loop_play ? ' · loop' : ''} · rate ${st.rate}`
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
  if (cfg.udp_ingest) {
    $('udp').innerHTML = `UDP ingest: <code>${esc(cfg.udp_ingest)}</code> (7-byte records: x u16le, y u16le, r, g, b)`;
  }
  await loadPlans();
  setInterval(refreshStatus, 500);
})();
