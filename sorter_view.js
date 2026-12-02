/* Draws the A/B sorting conveyor from a state snapshot. Shared by live.html and the offline replay.
 * state: {belt:[[id,label]|null x7], lanes:{A:[[id,label]],B:[...]}, blocked, motor, divert, state, track}
 */
'use strict';
(function (global) {
  const NS = 'http://www.w3.org/2000/svg';
  const X0 = 90, CELL = 100, BELT_Y = 120, BELT_H = 84, BOX = 62;
  const CSS = `
  .sv-belt{fill:#2a3439}.sv-chev{stroke:#56656b;stroke-width:3;fill:none;opacity:.75}
  .sv-running .sv-chevs{animation:sv-move var(--sv-tick,.5s) linear infinite}
  @keyframes sv-move{to{transform:translateX(${CELL / 2}px)}}
  .sv-frame{fill:#3e4c52;stroke:#7d9197;stroke-width:2}.sv-label{fill:#9fb1b7;font:600 12px Consolas,monospace;letter-spacing:.06em}
  .sv-big{fill:#dbe4e1;font:700 15px 'Segoe UI',sans-serif}
  .sv-box{transition:transform var(--sv-tick,.5s) linear}.sv-box rect{stroke-width:2}
  .sv-A rect{fill:#2f6fd0;stroke:#9cc3ff}.sv-B rect{fill:#d7782a;stroke:#ffd0a3}
  .sv-box text{fill:#fff;font:800 28px 'Segoe UI',sans-serif;text-anchor:middle}
  .sv-box .sv-id{font:600 11px Consolas,monospace;fill:#e9f0ff;opacity:.85}
  .sv-wrong rect{stroke:#ff4d4d;stroke-width:4}
  .sv-scan{stroke:#ff4545;stroke-width:3;opacity:0}.sv-scanning .sv-scan{opacity:.95}
  .sv-eye{fill:#4a5b60}.sv-eye.on{fill:#ffd65a}
  .sv-arm{transition:transform var(--sv-tick,.5s) ease;transform-origin:${X0 + 6 * CELL}px ${BELT_Y + 4}px}
  .sv-armA .sv-arm{transform:rotate(38deg)}
  .sv-lamp{opacity:.2}.sv-lamp.on{opacity:1}.sv-red.on{animation:sv-blink .8s steps(2) infinite}
  @keyframes sv-blink{50%{opacity:.25}}
  .sv-jam{display:none}.sv-blocked .sv-jam{display:inline}
  .sv-bin{fill:#1d2629;stroke:#6f8389;stroke-width:2}.sv-full .sv-bin{stroke:#ff6b5b;stroke-width:3}
  .sv-fulltag{display:none;fill:#ff8b7d;font:700 12px Consolas,monospace}.sv-full .sv-fulltag{display:inline}
  .sv-mem rect{fill:#162024;stroke:#4d6a74;stroke-dasharray:4 3}.sv-mem text{font:700 16px Consolas,monospace;fill:#9fe0bf;text-anchor:middle}
  .sv-mem .sv-miss rect{stroke:#ff6b5b;stroke-dasharray:none;stroke-width:2}.sv-mem .sv-miss text{fill:#ff8b7d}
  .sv-motor{fill:#3b535c;stroke:#90a8ae;stroke-width:2}.sv-running .sv-rotor{animation:sv-spin .6s linear infinite}
  .sv-rotor{transform-box:fill-box;transform-origin:center}@keyframes sv-spin{to{transform:rotate(360deg)}}
  @media(prefers-reduced-motion:reduce){.sv-box,.sv-arm{transition:none}.sv-running .sv-chevs,.sv-running .sv-rotor,.sv-red.on{animation:none}}`;

  function el(tag, attrs, parent, text) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }

  function createSorterView(host, meta) {
    const cap = meta.capacity || 4, cells = meta.cells || 7, scanner = meta.scanner || 2, div = meta.diverter || 6;
    const jam = meta.jam_cell || 4;
    const svg = el('svg', {viewBox: '0 0 980 400', role: 'img', 'aria-label':
      'Sorting conveyor: boxes enter on the left, a scanner reads A or B, and a diverter sends each box to lane A (down) or lane B (right).'});
    el('style', {}, svg, CSS);
    host.replaceChildren(svg);
    const cx = i => X0 + i * CELL;
    // floor + belt
    el('rect', {x: 0, y: 0, width: 980, height: 400, fill: '#141c1f'}, svg);
    el('rect', {x: X0 - 14, y: BELT_Y - 10, width: cells * CELL + 28, height: BELT_H + 20, rx: 8, class: 'sv-frame'}, svg);
    el('rect', {x: X0, y: BELT_Y, width: cells * CELL, height: BELT_H, class: 'sv-belt'}, svg);
    const clip = el('clipPath', {id: 'sv-clip'}, el('defs', {}, svg));
    el('rect', {x: X0, y: BELT_Y, width: cells * CELL, height: BELT_H}, clip);
    const chevs = el('g', {class: 'sv-chevs'}, el('g', {'clip-path': 'url(#sv-clip)'}, svg));
    for (let x = X0 - CELL; x < X0 + cells * CELL + CELL; x += CELL / 2)
      el('path', {d: `M${x} ${BELT_Y + 18}l14 ${BELT_H / 2 - 18}l-14 ${BELT_H / 2 - 18}`, class: 'sv-chev'}, chevs);
    for (let i = 1; i < cells; i++) el('line', {x1: cx(i), y1: BELT_Y, x2: cx(i), y2: BELT_Y + BELT_H, stroke: '#33424a', 'stroke-dasharray': '3 5'}, svg);
    // motor
    const motor = el('g', {}, svg);
    el('rect', {x: X0 - 70, y: BELT_Y + 18, width: 46, height: 48, rx: 6, class: 'sv-motor'}, motor);
    el('circle', {cx: X0 - 47, cy: BELT_Y + 42, r: 14, fill: '#2b3d43', stroke: '#90a8ae', 'stroke-width': 2}, motor);
    el('path', {d: `M${X0 - 47} ${BELT_Y + 30}v24M${X0 - 59} ${BELT_Y + 42}h24`, stroke: '#cfdcdf', 'stroke-width': 3, class: 'sv-rotor'}, motor);
    el('text', {x: X0 - 72, y: BELT_Y + 86, class: 'sv-label'}, svg, 'MOTOR');
    // infeed
    el('text', {x: cx(0) + 8, y: BELT_Y - 18, class: 'sv-label'}, svg, 'INFEED');
    el('path', {d: `M${cx(0) + 20} ${BELT_Y - 12}v8m0 0l-6-6m6 6l6-6`, stroke: '#9fb1b7', 'stroke-width': 2, fill: 'none'}, svg);
    // scanner arch
    const scan = el('g', {}, svg);
    el('path', {d: `M${cx(scanner) + 6} ${BELT_Y + BELT_H + 8}V${BELT_Y - 26}H${cx(scanner + 1) - 6}V${BELT_Y + BELT_H + 8}`,
      fill: 'none', stroke: '#7d9197', 'stroke-width': 6}, scan);
    el('line', {x1: cx(scanner) + 12, y1: BELT_Y - 20, x2: cx(scanner + 1) - 12, y2: BELT_Y + BELT_H, class: 'sv-scan'}, scan);
    el('text', {x: cx(scanner) - 6, y: BELT_Y - 34, class: 'sv-label'}, svg, 'LABEL SCANNER');
    const eyeScan = el('circle', {cx: cx(scanner) + 6, cy: BELT_Y - 26, r: 5, class: 'sv-eye'}, svg);
    // jam obstruction
    const jamG = el('g', {class: 'sv-jam'}, svg);
    el('rect', {x: cx(jam + 1) - 12, y: BELT_Y - 4, width: 18, height: BELT_H + 8, fill: '#ffc16b', stroke: '#822f24', 'stroke-width': 2}, jamG);
    for (let k = 0; k < 4; k++) el('path', {d: `M${cx(jam + 1) - 12} ${BELT_Y + 4 + k * 22}l18 12`, stroke: '#822f24', 'stroke-width': 5}, jamG);
    el('text', {x: cx(jam) + 6, y: BELT_Y + BELT_H + 30, fill: '#ffc16b', class: 'sv-label'}, jamG, 'JAM (TEST FAULT)');
    // diverter + lanes
    el('text', {x: cx(div) + 4, y: BELT_Y - 34, class: 'sv-label'}, svg, 'DIVERTER');
    const eyeDiv = el('circle', {cx: cx(div) + 6, cy: BELT_Y - 26, r: 5, class: 'sv-eye'}, svg);
    el('path', {d: `M${cx(div)} ${BELT_Y + BELT_H}h${CELL}l-10 46h-80z`, fill: '#26323a', stroke: '#6f8389', 'stroke-width': 2}, svg);
    const binA = el('g', {}, svg), binB = el('g', {}, svg);
    el('rect', {x: cx(div) - 18, y: BELT_Y + BELT_H + 46, width: CELL + 36, height: 140, rx: 8, class: 'sv-bin'}, binA);
    el('text', {x: cx(div) - 140, y: BELT_Y + BELT_H + 96, class: 'sv-big'}, binA, 'LANE A ↓');
    const countA = el('text', {x: cx(div) - 140, y: BELT_Y + BELT_H + 118, class: 'sv-label'}, binA, '');
    el('text', {x: cx(div) - 140, y: BELT_Y + BELT_H + 138, class: 'sv-fulltag'}, binA, 'FULL');
    el('path', {d: `M${cx(cells)} ${BELT_Y}h24v${BELT_H}h-24`, fill: '#26323a', stroke: '#6f8389', 'stroke-width': 2}, svg);
    el('rect', {x: cx(cells) + 26, y: BELT_Y - 40, width: 140, height: BELT_H + 80, rx: 8, class: 'sv-bin'}, binB);
    el('text', {x: cx(cells) + 40, y: BELT_Y + BELT_H + 70, class: 'sv-big'}, binB, 'LANE B →');
    const countB = el('text', {x: cx(cells) + 40, y: BELT_Y + BELT_H + 90, class: 'sv-label'}, binB, '');
    el('text', {x: cx(cells) + 40, y: BELT_Y + BELT_H + 110, class: 'sv-fulltag'}, binB, 'FULL');
    const armG = el('g', {}, svg);
    el('rect', {x: cx(div), y: BELT_Y - 2, width: CELL - 8, height: 10, rx: 4, fill: '#c9d6da', stroke: '#2c4148', 'stroke-width': 2, class: 'sv-arm'}, armG);
    el('circle', {cx: cx(div), cy: BELT_Y + 4, r: 7, fill: '#90a8ae'}, armG);
    // stack light
    const lamps = {};
    el('rect', {x: 22, y: 34, width: 6, height: 70, fill: '#4b5d63'}, svg);
    [['red', '#ff4a3d', 0], ['amber', '#ffb020', 1], ['green', '#3ddc84', 2]].forEach(([n, c, i]) => {
      lamps[n] = el('rect', {x: 14, y: 4 + i * 16, width: 22, height: 15, rx: 2, fill: c, class: `sv-lamp sv-${n}`}, svg);
    });
    // controller memory (track)
    const mem = el('g', {class: 'sv-mem'}, svg);
    el('text', {x: cx(scanner) + 22, y: 30, class: 'sv-label', 'text-anchor': 'start', style: 'text-anchor:start;font-size:12px;fill:#9fb1b7'},
      mem, "CONTROLLER'S MEMORY: WHERE IT THINKS EACH BOX IS");
    const memCells = [];
    for (let i = scanner; i <= div; i++) {
      const g = el('g', {}, mem);
      el('rect', {x: cx(i) + 22, y: 42, width: 56, height: 30, rx: 5}, g);
      memCells.push([g, el('text', {x: cx(i) + 50, y: 63}, g, '')]);
    }
    const layer = el('g', {}, svg);
    const boxes = new Map();

    function place(id, label, x, y, scale, wrong) {
      let g = boxes.get(id);
      if (!g) {
        g = el('g', {class: `sv-box sv-${label}`}, layer);
        el('rect', {x: 0, y: 0, width: BOX, height: BOX - 8, rx: 7}, g);
        el('text', {x: BOX / 2, y: 36}, g, label);
        el('text', {x: BOX / 2, y: 49, class: 'sv-id'}, g, '#' + id);
        g.style.transform = `translate(${cx(0) - 80}px, ${BELT_Y + 15}px) scale(1)`;
        boxes.set(id, g);
        g.getBoundingClientRect();
      }
      g.classList.toggle('sv-wrong', Boolean(wrong));
      g.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
      g.dataset.seen = '1';
    }

    function render(s, opts) {
      const o = opts || {};
      svg.style.setProperty('--sv-tick', (o.tick || 0.5) + 's');
      const running = s.motor === 'RUN';
      svg.classList.toggle('sv-running', running);
      svg.classList.toggle('sv-blocked', Boolean(s.blocked));
      svg.classList.toggle('sv-armA', running && s.divert === 'A');
      const belt = s.belt || [];
      svg.classList.toggle('sv-scanning', Boolean(belt[scanner]));
      eyeScan.classList.toggle('on', Boolean(belt[scanner]));
      eyeDiv.classList.toggle('on', Boolean(belt[div]));
      lamps.green.classList.toggle('on', running);
      lamps.amber.classList.toggle('on', s.state === 'READY' || s.state === 'HOLDING');
      lamps.red.classList.toggle('on', s.state === 'JAMMED' || Boolean(o.alarm));
      for (const g of boxes.values()) g.dataset.seen = '';
      belt.forEach((b, i) => { if (b) place(b[0], b[1], cx(i) + (CELL - BOX) / 2, BELT_Y + 15, 1); });
      const lanes = s.lanes || {A: [], B: []};
      lanes.A.forEach((b, k) => place(b[0], b[1], cx(div) - 8 + (k % 2) * 62, BELT_Y + BELT_H + 56 + Math.floor(k / 2) * 46 - (k >= cap ? 50 : 0), 0.85, b[1] !== 'A'));
      lanes.B.forEach((b, k) => place(b[0], b[1], cx(cells) + 36 + (k % 2) * 64, BELT_Y - 30 + Math.floor(k / 2) * 62 + (k >= cap ? 20 : 0), 0.85, b[1] !== 'B'));
      for (const [id, g] of boxes) if (!g.dataset.seen) { g.remove(); boxes.delete(id); }
      countA.textContent = `${lanes.A.length} / ${cap}`;
      countB.textContent = `${lanes.B.length} / ${cap}`;
      binA.classList.toggle('sv-full', lanes.A.length >= cap);
      binB.classList.toggle('sv-full', lanes.B.length >= cap);
      // track is the controller's belief when it decided; if it said RUN, every box has since moved one
      // cell, so shift the belief the same way before comparing it with the belt as drawn now.
      const track = s.track || '';
      memCells.forEach(([g, t], k) => {
        const raw = running ? (k === 0 ? '' : track[k - 1]) : track[k];
        const believed = raw && raw !== '.' ? raw : '';
        const real = belt[scanner + k] ? belt[scanner + k][1] : '';
        const unscanned = running && k === 0;   // a box that just reached the scanner is read next tick
        t.textContent = believed || (unscanned && real ? '?' : '·');
        g.classList.toggle('sv-miss', !unscanned && believed !== real);
      });
    }
    return {render, svg};
  }
  global.createSorterView = createSorterView;
})(window);
