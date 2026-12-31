const paths = {
  plus: 'M12 5v14M5 12h14', close: 'm6 6 12 12M6 18 18 6',
  panel: 'M4 4h16q1 0 1 1v14q0 1-1 1H4q-1 0-1-1V5q0-1 1-1ZM9 4v16',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6',
  refresh: 'M20 10A8 8 0 0 0 6 6L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5',
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 5 2c-1 1-2 1-2 3m0 3h.01',
  moon:'M20.8 14A9 9 0 0 1 10 3.2 9 9 0 1 0 20.8 14Z',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2',
  compass:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0Zm-5-5-3.2 6.8L7 17l3.2-6.8Z',
  shield:'M12 2 4 5v6q0 7 8 11 8-4 8-11V5ZM8 12l3 3 5-6',
  shuffle:'M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3M3 18h2q3 0 5-4m4-5q2-3 4-3h3m-3-3 3 3-3 3',
  arrow:'M4 12h16m-6-6 6 6-6 6', external:'M6 18 18 6M7 6h11v11',
  leaf:'M5 19C0 8 11 5 21 3q-1 21-16 16ZM3 22 15 10',
  chip:'M5 5h14v14H5ZM9 9h6v6H9ZM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  building:'M2 9 12 3l10 6ZM3 21h18M5 18V12m5 6V12m4 6V12m5 6V12',
  globe:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2q9 10 0 20-9-10 0-20Z',
  book:'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
  pulse:'M2 12h5l3-9 4 18 3-9h5', clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2',
  check:'m5 12 5 5L20 7', loading:'M21 12a9 9 0 1 1-9-9',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  copy:'M9 9h12v12H9ZM15 6V3H3v12h3',
  warning:'M12 3 1 21h22ZM12 10v4m0 3h.01'
};

export const $ = id => document.getElementById(id);

export function el(tag, className = '', ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', paths[name]);
  svg.append(path);
  return svg;
}

export function button(title, symbol, action, style = '') {
  const btn = el('button', style, ...(symbol ? [icon(symbol)] : []), title);
  btn.type = 'button';
  btn.addEventListener('click', action);
  return btn;
}

export function external(label, value, style = '') {
  try {
    const url = new URL(value);
    if (['https:', 'http:'].includes(url.protocol)) {
      const a = el('a', style, label);
      a.href = url.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      return a;
    }
  } catch {}
  return el('span', '', label);
}

export const statuses = {
  pending:'Queued', researching:'Researching', awaiting_approval:'Awaiting approval',
  writing:'Drafting', completed:'Completed', failed:'Failed', needs_review:'Needs review'
};
export function badge(code, title = statuses[code]) {
  return el('span', 'badge ' + code, title || 'Unknown');
}

export function date(value) {
  if (!value) return null;
  const time = new Date(/(Z|[+-]\d\d:\d\d)$/i.test(value) ? value : value + 'Z');
  return isNaN(time.getTime()) ? null : time;
}

export function timestamp(value) {
  const time = date(value);
  const node = el('time');
  if (time) {
    node.dateTime = time.toISOString();
    node.title = time.toLocaleString();
    node.textContent = time.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric'});
  }
  return node;
}

let dismissal;
export function toast(message) {
  clearTimeout(dismissal);
  $('toast').textContent = message;
  dismissal = setTimeout(() => $('toast').replaceChildren(), 3000);
}

export function download(file, name) {
  const link = el('a');
  link.download = name;
  link.href = URL.createObjectURL(file);
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  toast('Download started \u00b7 ' + name);
}
