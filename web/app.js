// Веб-демо: Python-пакет mailproc выполняется в браузере через Pyodide.
const $ = (id) => document.getElementById(id);

const TITLES = {
  cargo_request: 'Заявка на авиаперевозку',
  request_update: 'Уточнение к заявке',
  shipment_status: 'Статус отправки',
  documents: 'Документы',
  invoice: 'Счёт / оплата',
  marketing: 'Маркетинг / мероприятия',
  other: 'Прочее',
};
const SHORT = {
  cargo_request: 'заявка', request_update: 'уточнение', shipment_status: 'статус',
  documents: 'документы', invoice: 'счёт', marketing: 'рассылка', other: 'прочее',
};
const FIELD_RU = { route: 'маршрут', flight_date: 'дата рейса', weight: 'вес', cargo_type: 'тип груза' };
const FLAG_RU = {
  perishable: 'скоропортящийся', dangerous: 'опасный', temperature_control: 'температурный режим',
  live_animals: 'живые животные', valuable: 'ценный',
};

let py = null;       // экземпляр Pyodide
let analyze = null;  // функция analyze_json из mailproc.webapi
let samples = [];

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') node.className = v; else if (k === 'text') node.textContent = v; else node.setAttribute(k, v);
  }
  for (const kid of kids) if (kid != null) node.append(kid);
  return node;
}

function setEngine(state, text) {
  const e = $('engine');
  e.className = 'engine ' + state;
  $('engine-text').textContent = text;
}

async function boot() {
  try {
    py = await loadPyodide();
    const buf = await (await fetch('mailproc.zip')).arrayBuffer();
    py.unpackArchive(buf, 'zip');
    py.runPython('import mailproc.webapi as w');
    analyze = py.globals.get('w').analyze_json;
    setEngine('ready', 'Движок Python готов');
    $('run').disabled = false;
    refreshSamples();
    if ($('body').value.trim()) run();
  } catch (err) {
    console.error(err);
    setEngine('error', 'Не удалось загрузить движок');
  }
}

function runAnalyze(body, date) {
  return JSON.parse(analyze(body, '', date));
}

/* ---------- отображение ---------- */
function fmtDate(fd) {
  if (!fd || fd.precision === 'unknown' || !fd.date_from) return null;
  const f = (iso) => iso.split('-').reverse().join('.');
  if (fd.precision === 'range' && fd.date_to !== fd.date_from) {
    return { main: `${f(fd.date_from)} – ${f(fd.date_to)}`, sub: `диапазон, в письме: «${fd.raw}»` };
  }
  return { main: f(fd.date_from), sub: fd.year_inferred ? `в письме: «${fd.raw}», год достроен` : null };
}

function place(loc) {
  const s = el('span', { text: loc.name });
  if (loc.iata) s.append(el('span', { class: 'iata', text: loc.iata }));
  return s;
}

function field(label, content, { wide = false, missing = false, sub = null } = {}) {
  const dd = el('dd');
  if (missing) { dd.className = 'none'; dd.textContent = content; } else if (typeof content === 'string') dd.textContent = content; else dd.append(content);
  if (sub) dd.append(el('small', { text: sub }));
  return el('div', { class: (wide ? 'wide ' : '') + (missing ? 'missing' : '') }, el('dt', { text: label }), dd);
}

function render(r) {
  $('empty').hidden = true;
  $('out').hidden = false;

  const chip = $('chip');
  chip.textContent = r.is_relevant ? 'Релевантно' : 'Не заявка';
  chip.className = 'chip ' + (r.is_relevant ? 'yes' : 'no');
  $('cat').textContent = r.category_title;
  $('meter').style.width = Math.round(r.confidence * 100) + '%';
  $('conf-num').textContent = r.confidence.toFixed(2);

  const fields = $('fields');
  fields.replaceChildren();
  if (r.is_relevant) {
    // маршрут
    if (r.origin && r.destination) {
      const route = el('span', { class: 'route' }, place(r.origin), el('span', { class: 'arrow', text: '→' }), place(r.destination));
      fields.append(field('Маршрут', route, { wide: true }));
    } else {
      fields.append(field('Маршрут', 'не указан в письме', { wide: true, missing: true }));
    }
    // дата
    const d = fmtDate(r.flight_date);
    if (d) fields.append(field('Дата рейса', d.main, { sub: d.sub }));
    else fields.append(field('Дата рейса', r.flight_date && r.flight_date.raw ? `не указана («${r.flight_date.raw}»)` : 'не указана', { missing: true }));
    // вес
    if (r.weight) {
      const kg = Math.round(r.weight.kg * 100) / 100;
      const prev = r.weight.previous_kg ? `было ${r.weight.previous_kg.toLocaleString('ru-RU')} кг` : `в письме: «${r.weight.raw}»`;
      fields.append(field('Вес', `${kg.toLocaleString('ru-RU')} кг`, { sub: prev }));
    } else fields.append(field('Вес', 'не указан', { missing: true }));
    // груз
    if (r.cargo) {
      const wrap = el('span', { text: r.cargo.type });
      const box = el('div');
      box.append(wrap);
      for (const fl of r.cargo.flags) box.append(el('br'), el('span', { class: 'flag', text: FLAG_RU[fl] || fl }));
      fields.append(field('Тип груза', box, { wide: true, sub: `в письме: «${r.cargo.raw}»` }));
    } else fields.append(field('Тип груза', 'не указан', { wide: true, missing: true }));
  }

  const note = $('note');
  note.hidden = true;
  if (r.is_relevant && (r.needs_review || r.missing_fields.length)) {
    const parts = [];
    if (r.missing_fields.length) parts.push(`Не хватает: ${r.missing_fields.map((f) => FIELD_RU[f] || f).join(', ')}.`);
    if (r.category === 'request_update') parts.push('Это уточнение: его нужно связать с исходной заявкой.');
    else if (r.needs_review) parts.push('Менеджеру стоит переспросить у клиента.');
    note.replaceChildren(el('strong', { text: 'Нужна проверка оператором. ' }), document.createTextNode(parts.join(' ')));
    note.hidden = false;
  }

  const sig = $('signals');
  sig.replaceChildren(...r.signals.map((s) => el('li', { text: s })));
  $('json').textContent = JSON.stringify(r, null, 2);
}

function run() {
  const body = $('body').value.trim();
  if (!analyze) return;
  if (!body) { $('out').hidden = true; $('empty').hidden = false; return; }
  try { render(runAnalyze(body, $('received').value)); } catch (err) { console.error(err); }
}

/* ---------- примеры ---------- */
function buildSamples(list) {
  const ol = $('samples');
  ol.replaceChildren();
  list.forEach((s, i) => {
    const tag = el('span', { class: 'tag', text: '…' });
    tag.dataset.idx = i;
    const btn = el('button', { class: 'sample', type: 'button' },
      el('span', { class: 'n', text: String(i + 1).padStart(2, '0') }),
      el('span', { class: 't', text: s.body }), tag);
    btn.addEventListener('click', () => {
      $('body').value = s.body;
      if (s.received_at) $('received').value = s.received_at.slice(0, 10);
      markCurrent(i);
      run();
      if (window.innerWidth <= 860) $('result').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    ol.append(el('li', {}, btn));
  });
}

function markCurrent(i) {
  document.querySelectorAll('.sample').forEach((b, j) => { if (j !== i) b.removeAttribute('aria-current'); else b.setAttribute('aria-current', 'true'); });
}

function refreshSamples() {
  document.querySelectorAll('.tag[data-idx]').forEach((tag) => {
    const s = samples[+tag.dataset.idx];
    try {
      const r = runAnalyze(s.body, (s.received_at || '').slice(0, 10) || $('received').value);
      tag.textContent = SHORT[r.category] || r.category;
      tag.className = 'tag' + (r.is_relevant ? ' rel' : '');
    } catch (e) { tag.textContent = 'ошибка'; }
  });
}

/* ---------- события ---------- */
let timer;
$('body').addEventListener('input', () => {
  document.querySelectorAll('.sample').forEach((b) => b.removeAttribute('aria-current'));
  clearTimeout(timer); timer = setTimeout(run, 250);
});
$('received').addEventListener('change', run);
$('run').addEventListener('click', run);
$('clear').addEventListener('click', () => {
  $('body').value = ''; document.querySelectorAll('.sample').forEach((b) => b.removeAttribute('aria-current'));
  run(); $('body').focus();
});

fetch('emails.json').then((r) => r.json()).then((list) => {
  samples = list; buildSamples(list); if (analyze) refreshSamples();
});
boot();
