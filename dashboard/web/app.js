'use strict';
/* The page keeps its own state only in the URL hash: #island=<pinned key>&good=<open good>&range=15m|30m|1h|4h|all */

const $ = id => document.getElementById(id);
const NAME = 'Live Stats Dashboard (Tango)', POLL = 15000, RETRY = 3000, MIN = 60000, UPDATE = 90000;
const SPAN = { '15m': 15 * MIN, '30m': 30 * MIN, '1h': 60 * MIN, '4h': 240 * MIN, all: null };
const wide = matchMedia('(min-width: 1800px)');

let state = null, stateMark = '', stateAt = 0, stateRun = 0;   // last answer of /api/state and when it came
let detail = null, detailText = '', detailRun = 0;             // last answer of /api/good; {missing: true} if the island has none
let events = null, timer = 0, failed = false, missed = 0;         // missed: requests without an answer in a row
let shownAt = 0;                                               // when the page came into view, in ms since it was loaded
let curveText = '', curveId = 0;                               // the curves change once a minute, the figures every second
const names = new Map();                                       // good id -> name, for goods the current island does not have

/* ---------- texts ---------- */

const TEXTS = {
  de: {
    locale: 'de-DE', islands: 'Inseln', goods: 'Waren', detail: 'Ware im Detail', closed: 'Dashboard beendet',
    ranges: { '15m': '15 Minuten', '30m': '30 Minuten', '1h': '1 Stunde', '4h': '4 Stunden', all: 'Gesamt' },
    ago: v => `vor ${v}`, now: 'jetzt', follow: 'Folgen', short: n => `Mangel bei ${n} ${n === 1 ? 'Ware' : 'Waren'}`,
    error: 'Fehler, siehe dashboard.log', noGame: 'Anno läuft nicht', paused: 'Pause', live: 'Live', autosave: 'Autosave',
    noCurve: 'kein Verlauf', noCurveYet: 'Noch kein Verlauf', of: (a, b) => `${a} von ${b} t`, ofRoom: b => ` von ${b} t`,
    good: 'Ware', production: 'Produktion', consumption: 'Verbrauch', balance: 'Bilanz', imports: 'Importe', sales: 'Verkauf', bought: 'gekauft', purchase: 'Kauf', money: 'Geld ', unknown: 'unbekannt', soldTo: n => `verkauft an ${n}`, boughtFrom: n => `gekauft von ${n}`, lately: 'in den letzten 30 Minuten', stock: 'Lager', curve: 'Verlauf',
    noFigures: 'Noch keine Zahlen', pick: 'Wähle oben eine Insel', noGoods: 'Noch keine Waren',
    shortage: 'Mangel', shortages: n => `Mangel (${n})`, supplied: n => `Versorgt (${n})`, allSupplied: n => `Alles versorgt (${n})`,
    arrows: 'Pfeiltasten zeigen einzelne Werte.', both: 'Produktion und Verbrauch', perMinute: 'in t/min', inTons: 'in t', room: 'Platz',
    notHere: 'nicht auf der Insel', jam: 'Engpass', back: 'Zurück', thisGood: 'Diese Ware', missing: 'Auf dieser Insel nicht vorhanden',
    chain: 'Herstellung', usedBy: 'Wird gebraucht für',
    newer: v => `Version ${v} ist da.`, update: 'Aktualisieren', whatsNew: 'Was ist neu?', loading: v => `Version ${v} wird geladen …`,
    updating: 'Dashboard wird aktualisiert …', noUpdate: 'Das Aktualisieren hat nicht geklappt.', again: 'Noch einmal', byHand: 'Selbst herunterladen',
    oldMod: v => `Deine Mod zum Dashboard ist Version ${v}. Aktualisiere sie, sonst fehlen Funktionen, und starte das Spiel neu.`, toMod: 'Zur Mod auf mod.io',
  },
  en: {
    locale: 'en-US', islands: 'Islands', goods: 'Goods', detail: 'Details of a good', closed: 'Dashboard closed',
    ranges: { '15m': '15 minutes', '30m': '30 minutes', '1h': '1 hour', '4h': '4 hours', all: 'All' },
    ago: v => `${v} ago`, now: 'now', follow: 'Follow', short: n => `Shortage of ${n} ${n === 1 ? 'good' : 'goods'}`,
    error: 'Error, see dashboard.log', noGame: 'Anno is not running', paused: 'Paused', live: 'Live', autosave: 'Autosave',
    noCurve: 'no history', noCurveYet: 'No history yet', of: (a, b) => `${a} of ${b} t`, ofRoom: b => ` of ${b} t`,
    good: 'Good', production: 'Production', consumption: 'Consumption', balance: 'Balance', imports: 'Imports', sales: 'Sales', money: 'money ', bought: 'bought', lately: 'in the last 30 minutes', stock: 'Storage', curve: 'History',
    noFigures: 'No figures yet', pick: 'Select an island above', noGoods: 'No goods yet',
    shortage: 'Shortage', shortages: n => `Shortage (${n})`, supplied: n => `Supplied (${n})`, allSupplied: n => `All supplied (${n})`,
    arrows: 'Arrow keys show single values.', both: 'Production and consumption', perMinute: 'in t/min', inTons: 'in t', room: 'Capacity',
    notHere: 'not on this island', jam: 'Bottleneck', back: 'Back', thisGood: 'This good', missing: 'Not available on this island',
    chain: 'Production chain', usedBy: 'Needed for',
    newer: v => `Version ${v} is available.`, update: 'Update', whatsNew: 'What is new?', loading: v => `Downloading version ${v} …`,
    updating: 'Updating the dashboard …', noUpdate: 'The update did not work.', again: 'Try again', byHand: 'Download it yourself',
    oldMod: v => `Your mod for the dashboard is version ${v}. Update it, or some functions are missing, and restart the game.`, toMod: 'Mod on mod.io',
  },
};
let lang = '', L, one, whole;

/** The language comes with the first answer of the server; until then the one of the browser. */
function speak(wanted) {
  if (wanted === lang) return;
  lang = wanted;
  L = TEXTS[lang];
  one = new Intl.NumberFormat(L.locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  whole = new Intl.NumberFormat(L.locale, { maximumFractionDigits: 0 });
  document.documentElement.lang = lang;
  $('bar').setAttribute('aria-label', L.islands);
  $('list').setAttribute('aria-label', L.goods);
  $('detail').setAttribute('aria-label', L.detail);
  $('closed').textContent = L.closed;
  stateMark = curveText = detailText = '';                     // draw everything anew
}

/* ---------- small helpers ---------- */

/** Creates an element. Texts always become text nodes, names from the game are never read as HTML. */
function el(tag, props, ...kids) {
  const svg = ['svg', 'use', 'path', 'line', 'circle', 'text', 'rect'].includes(tag);
  const node = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) node[k] = v;
    else if (k === 'style') Object.assign(node.style, v);
    else node.setAttribute(k, v);
  }
  node.append(...kids.flat().filter(k => k != null && k !== false));
  return node;
}
/** Makes the children of a node look like the new ones, but keeps the nodes: figures come every second, and a click,
    a tooltip or the focus must not get lost. A figure (chart) stays untouched as long as its data-mark is the same. */
function update(box, ...kids) {
  const fresh = kids.flat().filter(k => k != null && k !== false);
  fresh.forEach((b, i) => box.childNodes[i] ? morph(box.childNodes[i], b) : box.append(b));
  while (box.childNodes.length > fresh.length) box.lastChild.remove();
}
function morph(a, b) {
  if (typeof b === 'string') b = document.createTextNode(b);
  if (a.nodeName !== b.nodeName || (a.dataset?.mark || '') !== (b.dataset?.mark || '')) return a.replaceWith(b);
  if (a.nodeType === 3) { if (a.data !== b.data) a.data = b.data; return; }
  if (a.dataset?.mark) return;
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name)) a.removeAttribute(name);
  for (const { name, value } of b.attributes) {
    if (a.getAttribute(name) === value) continue;
    if (name === 'style') a.style.cssText = value;             // the page's security policy refuses the attribute
    else a.setAttribute(name, value);
  }
  for (const on of ['onclick', 'onkeydown', 'onerror']) a[on] = b[on];
  update(a, [...b.childNodes]);
}
const sym = name => el('svg', { class: 'sym', 'aria-hidden': 'true' }, el('use', { href: '#' + name }));

const round = v => Math.round(v * 10) / 10 || 0;               // no "-0,0"
const rate = v => v == null ? '–' : (Math.abs(v) < 100 ? one : whole).format(round(v)).replace('-', '−');
const signed = v => (round(v) > 0 ? '+' : '') + rate(v);
const tons = v => v == null ? '–' : whole.format(v);
const sign = v => round(v) > 0 ? 'pos' : round(v) < 0 ? 'neg' : '';

function age(seconds) {
  if (seconds < 90) return L.ago(`${Math.max(0, Math.round(seconds))} s`);
  if (seconds < 5400) return L.ago(`${Math.round(seconds / 60)} min`);
  return L.ago(`${Math.round(seconds / 3600)} h`);
}
function gameTime(ms) {                                        // ms before now, in game time
  const m = Math.round(ms / MIN), h = Math.floor(m / 60), rest = m % 60;
  if (m <= 0) return L.now;
  if (!h) return L.ago(`${m} min`);
  return L.ago(rest === 30 ? `${one.format(h + .5)} h` : `${h} h` + (rest ? ` ${rest} min` : ''));
}

function hash() {
  const p = new URLSearchParams(location.hash.slice(1));
  return { island: +p.get('island') || null, good: +p.get('good') || null, range: p.get('range') in SPAN ? p.get('range') : '1h' };
}
function go(change) {
  const h = { ...hash(), ...change }, p = new URLSearchParams();
  if (h.island) p.set('island', h.island);
  if (h.good) p.set('good', h.good);
  if (h.range !== '1h') p.set('range', h.range);
  location.replace('#' + p);                                   // a window with a history cannot close itself
}

const noIcon = new Set();                                      // icon files that failed once
function icon(good) {
  if (!good.icon || noIcon.has(good.icon)) return el('span', { class: 'icon', 'aria-hidden': 'true' }, (good.name || '?')[0]);
  const img = el('img', { class: 'icon', src: good.icon, alt: '' });
  img.onerror = () => { noIcon.add(good.icon); img.replaceWith(icon(good)); };
  return img;
}

/* ---------- loading ---------- */

async function get(url) {
  const r = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
  return { status: r.status, text: r.ok ? await r.text() : '' };
}

async function load() {
  clearTimeout(timer);
  const run = ++stateRun;
  try {
    const answer = await get('/api/state?island=' + (hash().island || 'auto'));
    if (run !== stateRun) return;
    missed = 0;
    if (!$('gone').hidden && answer.text) return location.reload();       // it was restarted, maybe with a newer page
    failed = !answer.text;
    if (answer.text) {
      stateAt = Date.now();
      const before = state?.status.version;
      state = JSON.parse(answer.text);
      if (before != null && before !== state.status.version) return location.reload();       // so soon that it was not missed
      speak(state.status.lang);
      const mark = JSON.stringify([state.status.game, state.current, state.islands, state.island]), changed = mark !== stateMark;
      stateMark = mark;
      for (const g of state.island?.goods || []) names.set(g.id, g.name);
      const pinned = hash().island;
      if (pinned && state.status.play && !state.islands.some(i => i.key === pinned)) return go({ island: null });  // other savegame
      if (changed) { renderBar(); renderList(); }
      renderNews();
      loadDetail();
    } else if (!state) state = { status: {}, islands: [], island: null };
    renderHead();
    if (!events || events.readyState === EventSource.CLOSED) listen();
    timer = setTimeout(load, POLL);
  } catch {
    if (run !== stateRun) return;
    const over = ++missed * RETRY >= UPDATE;                   // not by the clock: the PC may have slept
    $('closed').textContent = state?.status.update?.step === 'loading' && !over ? L.updating : L.closed;
    $('gone').hidden = false;
    if (!over) return void (timer = setTimeout(load, RETRY));
    events?.close();                                           // by now any other program may have this address
    document.title = L.closed;                                 // no longer the dashboard's window: the next start opens a new one
  }
}

async function loadDetail() {
  const { good, range } = hash(), island = state?.island, run = ++detailRun;
  document.body.classList.toggle('open', !!(good && island));
  $('detail').hidden = !(good && island);
  if (!good || !island) { detail = null; detailText = ''; return; }
  const wanted = `${island.key} ${good} ${range}`;
  if (!detailText.startsWith(wanted + ' ')) $('detail').classList.add('busy');
  let got;
  try { got = await get(`/api/good?island=${island.key}&good=${good}&range=${range}`); } catch { return; }
  if (run !== detailRun) return;
  $('detail').classList.remove('busy');
  const text = got.text;
  if (got.status >= 500) { failed = true; return renderHead(); }
  const mark = `${wanted} ${text}`;
  if (mark === detailText) return;
  detailText = mark;
  const answer = text ? JSON.parse(text) : {};
  detail = answer.good ? { ...answer, range } : { missing: true };
  renderDetail();
}

function listen() {
  events?.close();
  events = new EventSource('/api/events');
  events.onmessage = e => {
    const msg = JSON.parse(e.data);
    if (msg.type === 'end') {                                            // a page in a normal tab stays and says so
      if (state) state.status.update = null;
      return window.close();
    }
    if (msg.type === 'reload') return location.reload();                  // first start: the game's font is there now
    if (msg.type === 'island' && state) { state.current = msg.key; renderBar(); }
    load();
  };
  events.onerror = () => { if (events.readyState !== EventSource.CLOSED && $('gone').hidden) load(); };
}

/* ---------- island bar and header ---------- */

function renderBar() {
  const pinned = hash().island, shown = pinned || state.current;
  const follow = el('button', {
    'aria-pressed': String(!pinned),
    onclick: () => go({ island: pinned ? null : state.island?.key }),
  }, sym('eye'), L.follow);
  const provinces = Map.groupBy(state.islands, i => i.province);
  update($('bar'), follow, ...[...provinces].map(([name, islands]) => el('div', { class: 'group' },
    el('span', { class: 'muted' }, name),
    islands.map(i => el('button', { 'aria-pressed': String(i.key === shown), title: i.name, onclick: () => go({ island: i.key }) },
      i.key === state.current && sym('eye'),
      el('span', { class: 'cut' }, i.name),
      i.shortages > 0 && el('span', { class: 'count', title: L.short(i.shortages) }, sym('down'), i.shortages))))));
}

/** A newer version of this program, and a mod that is too old for it. */
function renderNews() {
  const { update: news, old_mod: old } = state.status;
  const link = (page, text) => el('a', { href: page, target: '_blank', rel: 'noreferrer' }, text);
  // not at once: another page could put this one under a double click that is meant for itself
  const start = () => { if (performance.now() - shownAt > 1000) fetch('/api/update', { method: 'POST' }).then(load, load); };
  const button = text => el('button', { onclick: start }, text);
  const row = (symbol, ...parts) => el('div', { class: 'hint' }, sym(symbol), ...parts);
  update($('news'),
    news?.step === 'new' && row('info', L.newer(news.version), button(L.update), link(news.page, L.whatsNew)),
    news?.step === 'loading' && row('info', L.loading(news.version)),
    news?.step === 'failed' && row('warn', L.noUpdate, button(L.again), link(news.page, L.byHand)),
    old && row('warn', L.oldMod(old.version), link(old.page, L.toMod)));
}

function hints() {
  const s = state.status, out = [];
  if (failed) out.push(['warn', L.error]);
  if (s.game === false) out.push(['info', L.noGame]);
  else if (s.paused) out.push(['pause', L.paused]);
  return out;
}

function renderHead() {
  const s = state.status, island = state.island;
  const past = (Date.now() - stateAt) / 1000;
  const save = s.save_age == null ? null : age(s.save_age + past);
  const live = island?.source === 'live' && s.live_age != null;
  const parts = !island ? [] : live
    ? [el('span', { class: 'dot on' }), s.live === 'mod' && (s.paused || s.live_age + past < 15) ? L.live : `${L.live}, ${age(s.live_age + past)}`]
    : [el('span', { class: 'dot' }), save ? `${L.autosave}, ${save}` : L.autosave];
  update($('head'),
    ...island ? [el('h1', { class: 'cut', title: island.name }, island.name), el('span', { class: 'province' }, island.province)] : [],
    ...hints().map(([symbol, text]) => el('div', { class: 'hint' }, sym(symbol), text)),
    el('span', { class: 'age' }, parts));
  const program = `${NAME} ${state.status.version || ''}`.trim();
  document.title = island ? `${island.name} – ${program}` : program;
}

/* ---------- goods list ---------- */

const none = v => el('span', { class: 'muted' }, v == null ? '–' : '0');
const pair = (v, max) => !v && !max ? none(v) : el('span', {}, rate(v), el('span', { class: 'max' }, '/' + rate(max)));
const meter = (part, kind) => el('div', { class: 'meter' }, el('i', { class: kind, style: { width: 100 * Math.min(1, Math.max(0, part || 0)) + '%' } }));
const plain = v => v && round(v) ? el('span', {}, rate(v)) : none(v);
// tons sold to others, not a rate; below zero: bought from them
const sales = v => v ? el('span', {}, v > 0 ? `${tons(v)} t` : `${L.bought} ${tons(-v)} t`) : none(v);
const balance = v => el('span', { class: 'bal' }, el('span', { class: sign(v) }, signed(v)),
  el('span', { class: 'band ' + sign(v) }, sign(v) && sym(sign(v) === 'pos' ? 'up' : 'down')));

function spark(values) {
  const v = values || [], known = v.filter(x => x != null);
  if (!known.length) return el('span', { class: 'muted' }, L.noCurve);
  const hi = Math.max(0, ...known), lo = Math.min(0, ...known), size = Math.max(hi - lo, .5), mid = (hi + lo) / 2;
  const X = i => v.length > 1 ? 100 * i / (v.length - 1) : 100, Y = x => 15 - (x - mid) / size * 24;
  const pt = (i, x) => `${X(i).toFixed(2)} ${Y(x).toFixed(2)}`;
  let line = '', above = '', below = '';
  v.forEach((b, i) => {
    if (b == null) return;
    const a = v[i - 1];
    line += (a == null ? 'M' : 'L') + pt(i, b) + (a == null ? 'h.01' : '');
    if (a == null) return;
    const cut = a * b < 0 ? i - 1 + a / (a - b) : null;       // where the line crosses zero
    const area = (from, x, to, y) => `M${pt(from, 0)}L${pt(from, x)}L${pt(to, y)}L${pt(to, 0)}Z`;
    const pieces = cut == null ? [[i - 1, a, i, b]] : [[i - 1, a, cut, 0], [cut, 0, i, b]];
    for (const p of pieces) if (p[1] + p[3] > 0) above += area(...p); else if (p[1] + p[3] < 0) below += area(...p);
  });
  const last = v.findLastIndex(x => x != null);
  return el('svg', { class: 'spark', viewBox: '0 0 100 30', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
    el('path', { class: 'above', d: above }), el('path', { class: 'below', d: below }),
    el('path', { class: 'zero', d: `M0 ${Y(0)}H100` }), el('path', { class: 'line', d: line }),
    el('path', { class: 'end', d: `M${pt(last, v[last])}h.01` }));
}

function goodRow(g, open) {
  return el('tr', {
    class: 'good' + (g.shortage ? ' short' : '') + (g.id === open ? ' picked' : ''), tabindex: 0, 'data-good': g.id,
    onclick: () => go({ good: g.id === open ? null : g.id }),
    onkeydown: e => { if (e.key === 'Enter') go({ good: g.id }); },
  },
    el('th', { scope: 'row' }, el('div', {}, icon(g), el('span', { class: 'cut', title: g.name }, g.name))),
    el('td', {}, pair(g.prod, g.prod_max), g.prod_max > 0 && meter(g.prod / g.prod_max, 'prod')),
    el('td', {}, pair(g.cons, g.cons_max), g.cons_max > 0 && meter(g.cons / g.cons_max, 'cons')),
    el('td', {}, balance(g.balance)),
    el('td', {}, plain(g.imports)),
    el('td', {}, sales(g.sold)),
    g.capacity ? el('td', { title: L.of(tons(g.stock), tons(g.capacity)) }, tons(g.stock), meter(g.stock / g.capacity)) : el('td', {}, tons(g.stock)),
    el('td', {}, spark(g.spark)));
}

function table(rows) {
  const head = (symbol, name, hint) => el('th', { scope: 'col', title: hint }, sym(symbol), ' ' + name);
  return el('table', { class: 'goods' },
    el('colgroup', {}, ['name', 'pair', 'pair', 'bal', 'imp', 'sold', 'sto', 'cur'].map(c => el('col', { class: 'c-' + c }))),
    el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, L.good), head('gear', L.production), head('shop', L.consumption),
      head('balance', L.balance), head('ship', L.imports), head('coin', L.sales, L.lately), head('store', L.stock), head('curve', L.curve))),
    el('tbody', {}, rows));
}

const card = title => el('div', { class: 'card' }, el('h2', {}, title));

function message() {
  const s = state.status, goods = state.island?.goods;
  if (!state.islands.length) return card(s.game === false ? L.noGame : L.noFigures);
  if (!goods) return card(L.pick);
  if (!goods.length) return card(L.noGoods);
}

function renderList() {
  const list = $('list'), top = list.scrollTop, focus = document.activeElement?.dataset?.good, open = hash().good;
  const empty = message();
  if (empty) return update(list, empty);
  const goods = state.island.goods, short = goods.filter(g => g.shortage), rest = goods.filter(g => !g.shortage);
  const title = (symbol, text) => el('tr', { class: 'head' }, el('td', { colspan: 8 }, symbol && sym(symbol), ` ${text}`));
  const rows = [
    ...short.length ? [title('warn', L.shortages(short.length)), ...short.map(g => goodRow(g, open))] : [],
    ...rest.length ? [title('', short.length ? L.supplied(rest.length) : L.allSupplied(rest.length)), ...rest.map(g => goodRow(g, open))] : [],
  ];
  // two columns when there is room: fill the first one down to the window edge, then share evenly
  const room = Math.floor((list.clientHeight - 48) / 38);
  let cut = rows.length;
  if (wide.matches && !open && rows.length > room) {
    cut = Math.max(room, Math.ceil(rows.length / 2));
    if (rows[cut - 1].className === 'head') cut--;
  }
  update(list, table(rows.slice(0, cut)), ...cut < rows.length ? [table(rows.slice(cut))] : []);
  list.scrollTop = top;
  if (focus) list.querySelector(`[data-good="${focus}"]`)?.focus({ preventScroll: true });
}

/* ---------- detail of one good ---------- */

function ticks(lo, hi, count) {
  const raw = (hi - lo) / count, p = 10 ** Math.floor(Math.log10(raw)), steps = [.5, 1, 2, 5, 10];
  for (let i = steps.findIndex(f => f * p >= raw); ; i--) {
    const step = steps[i] * p, out = [];
    for (let v = Math.ceil(lo / step - 1e-9); v * step <= hi + 1e-9; v++) out.push(+(v * step).toPrecision(6));
    if (out.length > 1 || !i) return out;                      // a single label is no scale
  }
}

/** Line chart on one axis. series: [{name, color, v}], all on the times t. limit: optional dashed line {name, value}. */
function chart({ title, unit, series, t, from, to, height, format, limit, mark, deals = [] }) {
  const caption = el('figcaption', {}, el('span', {}, title, el('span', { class: 'muted' }, ` ${unit}`)),
    series.length > 1 && series.map(s => el('span', { class: 'key' }, el('i', { style: { background: s.color } }), s.name)));
  const known = series.flatMap(s => s.v).filter(v => v != null);
  if (!known.length) return el('figure', { 'data-mark': mark }, caption, el('div', { class: 'nodata' }, L.noCurveYet));

  const W = $('detail').clientWidth - 36, left = 46, right = 112, top = 8, bottom = 24, w = W - left - right, h = height - top - bottom;
  const steps = ticks(Math.min(0, ...known), Math.max(1, ...known, limit ? limit.value : 0) * 1.02, height > 200 ? 4 : 2);
  const grow = steps[1] - steps[0], min = Math.min(0, ...known), max = Math.max(...known, limit ? limit.value : 0);
  if (steps[0] - min > .3 * grow) steps.unshift(steps[0] - grow);
  if (max - steps.at(-1) > .3 * grow) steps.push(steps.at(-1) + grow);
  const lo = Math.min(steps[0], min), hi = Math.max(steps.at(-1), max);
  const X = x => left + w * (x - from) / (to - from), Y = v => top + h * (hi - v) / (hi - lo);
  const svg = el('svg', { class: 'chart', height, viewBox: `0 0 ${W} ${height}`, tabindex: 0, role: 'img', 'aria-label': `${title}. ${L.arrows}` });

  for (const v of steps) svg.append(
    el('line', { class: v === 0 ? 'base' : 'grid', x1: left, x2: left + w, y1: Y(v), y2: Y(v) }),
    el('text', { x: left - 8, y: Y(v) + 5, 'text-anchor': 'end' }, (grow < 1 ? one : whole).format(v).replace('-', '−')));
  const span = (to - from) / MIN, step = [1, 2, 5, 10, 15, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 2880, 7200, 14400, 43200].find(s => span / s <= Math.max(2, w / 110)) || span;
  for (let m = 0; m <= span + .5; m += step) svg.append(
    el('text', { x: X(to - m * MIN), y: height - 5, 'text-anchor': 'middle' }, gameTime(m * MIN)));
  if (limit) svg.append(el('line', { class: 'limit', x1: left, x2: left + w, y1: Y(limit.value), y2: Y(limit.value) }));

  const labels = limit ? [{ text: `${limit.name} ${format(limit.value)}`, y: Y(limit.value), x: left + w }] : [];
  for (const s of series) {
    let d = '', last = -1;
    s.v.forEach((v, i) => {
      if (v == null || t[i] < from) return;
      d += (last === i - 1 && last >= 0 ? 'L' : 'M') + `${X(t[i]).toFixed(1)} ${Y(v).toFixed(1)}` + (last === i - 1 && last >= 0 ? '' : 'h.01');
      last = i;
      if (s.v[i - 1] == null && s.v[i + 1] == null) svg.append(el('circle', { cx: X(t[i]), cy: Y(v), r: 2.5, style: { fill: s.color } }));
    });
    if (last < 0) continue;
    svg.append(el('path', { class: 'line', d, style: { stroke: s.color } }));
    labels.push({ text: series.length > 1 && s.name, y: Y(s.v[last]), x: X(t[last]), color: s.color });
  }
  // names at the line ends, moved apart where they would touch
  const named = labels.filter(l => l.text).sort((a, b) => a.y - b.y);
  named.forEach((l, i) => { l.at = Math.max(l.y, i ? named[i - 1].at + 17 : 0); });
  for (let i = named.length - 1; i >= 0; i--) named[i].at = Math.min(named[i].at, i + 1 < named.length ? named[i + 1].at - 17 : top + h);
  for (const l of named) svg.append(
    el('path', { class: 'lead', d: `M${l.x + 5} ${l.y}L${left + w + 10} ${l.at}` }), el('text', { x: left + w + 14, y: l.at + 5 }, l.text));
  for (const l of labels) if (l.color) svg.append(el('circle', { class: 'dot', cx: l.x, cy: l.y, r: 5, style: { fill: l.color } }));

  // crosshair and tooltip, by pointer or arrow keys
  const cross = el('line', { class: 'cross', y1: top, y2: top + h, visibility: 'hidden' });
  const dots = series.map(s => el('circle', { class: 'dot', r: 4, visibility: 'hidden', style: { fill: s.color } }));
  const tip = el('div', { class: 'tip', hidden: '' });
  const seen = t.map((_, i) => i).filter(i => t[i] >= from && series.some(s => s.v[i] != null));
  let at = -1;
  const nearest = x => seen.reduce((best, i, n) => Math.abs(X(t[i]) - x) < Math.abs(X(t[seen[best]]) - x) ? n : best, 0);
  // trades with others: a marker on the line at the nearest value, their figures in the tooltip
  const trades = deals.filter(d => d.t >= from && seen.length).map(d => ({ ...d, n: nearest(X(d.t)) }));
  const shape = d => 'deal ' + (d.tons < 0 ? 'sold' : 'bought');
  for (const d of trades) {
    const i = seen[d.n];
    svg.append(el('path', { class: shape(d), d: `M${X(t[i])} ${Y(series[0].v[i]) - 7}l7 7l-7 7l-7 -7z` }));
  }
  if (trades.length) caption.append(...[[true, L.sales], [false, L.purchase]].filter(([sold]) => trades.some(d => d.tons < 0 === sold))
    .map(([sold, name]) => el('span', { class: 'key' }, el('b', { class: shape({ tons: sold ? -1 : 1 }) }), name)));
  const trade = d => el('div', {}, el('b', { class: shape(d) }), el('b', {}, `${tons(Math.abs(d.tons))} t`),
    (d.tons < 0 ? L.soldTo : L.boughtFrom)(d.name || L.unknown), d.money != null && el('b', {}, el('span', { class: 'coin', role: 'img', 'aria-label': L.money }), whole.format(d.money)));
  const show = n => {
    at = n;
    const i = seen[n], x = X(t[i]);
    cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.setAttribute('visibility', 'visible');
    series.forEach((s, k) => {
      dots[k].setAttribute('visibility', s.v[i] == null ? 'hidden' : 'visible');
      if (s.v[i] != null) { dots[k].setAttribute('cx', x); dots[k].setAttribute('cy', Y(s.v[i])); }
    });
    tip.replaceChildren(gameTime(to - t[i]), ...series.map(s => el('div', {}, el('i', { style: { background: s.color } }), el('b', {}, format(s.v[i])), s.name)), ...trades.filter(d => d.n === n).map(trade));
    tip.hidden = false;
    Object.assign(tip.style, x > left + w * .6 ? { left: 'auto', right: W - x + 14 + 'px' } : { right: 'auto', left: x + 14 + 'px' }, { top: top + 34 + 'px' });
  };
  const hide = () => { at = -1; tip.hidden = true; for (const m of [cross, ...dots]) m.setAttribute('visibility', 'hidden'); };
  svg.append(cross, ...dots);
  svg.addEventListener('pointermove', e => {
    const x = (e.clientX - svg.getBoundingClientRect().left);
    const off = d => Math.abs(X(t[seen[d.n]]) - x), hit = trades.filter(d => off(d) <= 7).sort((a, b) => off(a) - off(b))[0];
    show(hit ? hit.n : nearest(x));                          // a marker is easier to hit than a value
  });
  svg.addEventListener('pointerleave', hide);
  svg.addEventListener('blur', hide);
  svg.addEventListener('keydown', e => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!move) return;
    e.preventDefault();
    show(at < 0 ? seen.length - 1 : Math.min(seen.length - 1, Math.max(0, at + move)));
  });
  return el('figure', { 'data-mark': mark }, caption, svg, tip);
}

function charts() {
  const { curve: c, clock, good, range } = detail;
  const text = JSON.stringify([good.id, range, c, good.capacity, $('detail').clientWidth]);
  if (text === curveText && $('detail').querySelector('figure')) return [0, 1].map(i => el('figure', { 'data-mark': `${curveId} ${i}` }));
  curveText = text;
  curveId++;
  const all = [...c.t, ...c.stock_t], to = Math.max(clock, ...all);
  const from = Math.min(range === 'all' ? Math.min(to, ...all) : to - SPAN[range], to - 10 * MIN);
  const css = name => getComputedStyle(document.documentElement).getPropertyValue('--' + name);
  const series = [{ name: L.production, color: css('prod'), v: c.prod }, { name: L.consumption, color: css('cons'), v: c.cons }];
  if (c.imports.some(v => v)) series.push({ name: L.imports, color: css('imports'), v: c.imports });
  return [
    chart({ title: L.both, unit: L.perMinute, series, t: c.t, from, to, height: 220, format: rate, mark: `${curveId} 0` }),
    chart({ title: L.stock, unit: L.inTons, series: [{ name: L.stock, color: css('stock'), v: c.stock }], t: c.stock_t, from, to, height: 120, format: tons, mark: `${curveId} 1`,
      limit: good.capacity && { name: L.room, value: good.capacity }, deals: c.deals }),
  ];
}

function link(good, building, count, { self, jam } = {}) {
  // without an autosave the number of buildings is unknown, but a possible rate shows that there are some
  const what = !building ? L.notHere : count ? `${count} × ${building}` : good.prod_max > 0 ? building : `0 × ${building}`;
  return el(self ? 'div' : 'button', { class: 'link' + (jam ? ' jam' : self ? ' self' : ''), onclick: self ? null : () => go({ good: good.id }) },
    el('div', { class: 'who' }, icon(good), el('div', {}, el('div', { class: 'cut', title: good.name }, good.name), el('small', { class: 'cut' }, what)),
      jam && el('span', { class: 'badge' }, sym('warn'), L.jam)),
    pair(good.prod, good.prod_max), pair(good.cons, good.cons_max), balance(good.balance), plain(good.imports));
}

const tree = (n, self) => el('li', {}, link(n.good, n.building, n.count, { self, jam: n.bottleneck }), n.inputs.length > 0 && el('ul', {}, n.inputs.map(i => tree(i))));

function renderDetail() {
  const box = $('detail'), top = box.scrollTop, close = el('button', { onclick: () => go({ good: null }) }, sym('back'), L.back);
  if (detail.missing) {
    return update(box, el('div', { class: 'dhead' }, el('h2', {}, names.get(hash().good) || L.thisGood), close),
      el('p', { class: 'nodata' }, L.missing));
  }
  const { good: g, range, chain } = detail;
  const tile = (symbol, name, value) => el('div', {}, el('dt', {}, sym(symbol), name), el('dd', {}, value));
  const titles = () => el('div', { class: 'link titles' }, el('span'), el('span', {}, L.production), el('span', {}, L.consumption), el('span', {}, L.balance), el('span', {}, L.imports));
  update(box,
    el('div', { class: 'dhead' }, icon(g), el('h2', { class: 'cut', title: g.name }, g.name), g.shortage && el('span', { class: 'badge' }, sym('warn'), L.shortage), close),
    el('dl', { class: 'tiles' },
      tile('gear', L.production, pair(g.prod, g.prod_max)), tile('shop', L.consumption, pair(g.cons, g.cons_max)), tile('balance', L.balance, balance(g.balance)),
      tile('ship', L.imports, plain(g.imports)), tile('coin', `${L.sales} (30 min)`, sales(g.sold)),
      tile('store', L.stock, [tons(g.stock), g.capacity && el('small', {}, L.ofRoom(tons(g.capacity)))])),
    el('div', { class: 'ranges' }, Object.entries(L.ranges).map(([key, name]) => el('button', { 'aria-pressed': String(key === range), onclick: () => go({ range: key }) }, name))),
    ...charts(),
    el('h3', {}, L.chain), el('div', { class: 'chain' }, titles(), el('ul', {}, tree(chain.node, true))),
    ...chain.used_by.length ? [el('h3', {}, L.usedBy),
      el('div', { class: 'chain' }, titles(), chain.used_by.map(u => link(u.out, u.building, u.count)))] : []);
  box.scrollTop = top;
}

/* ---------- start ---------- */

let shownGood = null;
speak(navigator.language.startsWith('de') ? 'de' : 'en');
addEventListener('hashchange', () => {
  if (!state) return;
  const { good, island } = hash();
  const isShown = (island || state.current) === state.island?.key;
  if (good !== shownGood) $('detail').scrollTop = 0;
  renderBar();
  if (isShown) { loadDetail(); renderList(); } else load();
  document.querySelector(`[data-good="${good || shownGood}"]`)?.scrollIntoView({ block: 'nearest' });
  shownGood = good;
});
addEventListener('keydown', e => { if (e.key === 'Escape' && hash().good) go({ good: null }); });
addEventListener('visibilitychange', () => { shownAt = performance.now(); });
let resized = 0;
addEventListener('resize', () => {
  cancelAnimationFrame(resized);
  resized = requestAnimationFrame(() => { if (state) { renderList(); if (detail && !$('detail').hidden) renderDetail(); } });
});
setInterval(() => { if (state && $('gone').hidden) renderHead(); }, 1000);
shownGood = hash().good;
load();
