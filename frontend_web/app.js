import {api} from './api.js';
import {$, el, button, icon, badge, timestamp, date, statuses, external, toast} from './ui.js';
import {markdown, report} from './report.js';

for (const node of document.querySelectorAll('[data-icon]')) node.prepend(icon(node.dataset.icon));
$('start').append(icon('arrow'));

function theme(mode) {
  document.documentElement.dataset.theme = mode;
  const dark = mode === 'dark';
  $('theme').setAttribute('aria-pressed',String(dark));
  $('theme').replaceChildren(icon(dark ? 'sun' : 'moon'),dark ? 'Light mode' : 'Dark mode');
}
theme(document.documentElement.dataset.theme);
$('theme').onclick = () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  theme(next);
  try { localStorage.setItem('theme', next); } catch {}
};
$('guide').onclick = () => $('help').showModal();
$('help').querySelector('button').onclick = () => $('help').close();

const mobile = matchMedia('(max-width:960px)');
let collapsed = false;
function sidebar(open = false) {
  const drawer = mobile.matches && open;
  document.body.classList.toggle('rail-hidden', !mobile.matches && collapsed);
  $('sidebar').inert = mobile.matches ? !drawer : collapsed;
  $('sidebar').classList.toggle('open',drawer);
  $('shade').hidden = !drawer;
  $('page').inert = drawer;
  $('toggle').setAttribute('aria-expanded', String(mobile.matches ? drawer : !collapsed));
  if (drawer) $('close').focus();
}
sidebar();
mobile.addEventListener('change', () => sidebar());
$('toggle').onclick = () => {
  if (!mobile.matches) collapsed = !collapsed;
  sidebar(true);
};
$('close').onclick = $('shade').onclick = () => { sidebar(); $('toggle').focus(); };
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('shade').hidden) $('close').click();
});

const ideas = [
  ['leaf','Agrivoltaics and the future of commercial farming'],
  ['chip','The impact of generative AI on higher education'],
  ['building','Economic effects of a four-day workweek'],
  ['globe','How cities are adapting to extreme heat'],
  ['book','Open access and the reach of scientific research'],
  ['pulse','Wearable devices in preventive healthcare'],
  ['leaf','Green hydrogen for low-carbon steel production'],
  ['chip','Energy demand of data centers and AI workloads'],
  ['building','Housing affordability and public transit access']
];
let group = 0;
function suggestions() {
  $('topics').replaceChildren(...ideas.slice(group,group+3).map(([symbol,title])=>{
    const btn = button('',null,()=>{
      $('topic').value = title;
      $('topic').focus();
      $('topic').dispatchEvent(new Event('input'));
    });
    btn.replaceChildren(el('span','tile',icon(symbol)),icon('external'),el('span','',title));
    return btn;
  }));
}
$('shuffle').onclick = () => {group = (group+3)%ideas.length; suggestions();};
suggestions();

let sessions = [];
let historyRequest = 0;
let active;
let timer, clock;
const phases = ['researching','awaiting_approval','writing','completed'];
const loading = () => el('div','skeleton');
function drawHistory() {
  const filter = $('filter').value.trim().toLowerCase();
  const items = sessions.filter(s=>s.topic.toLowerCase().includes(filter));
  const nav = $('history');
  const scroll = nav.scrollTop;
  nav.replaceChildren(...items.map(row => {
    const link = el('a','',el('strong','',row.topic),
      el('div','row',badge(row.status),timestamp(row.created_at)));
    link.href = '#session-' + row.id;
    link.title = row.topic;
    if (row.id === active?.id) link.setAttribute('aria-current','page');
    link.onclick = event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      navigate(row.id);
    };
    return link;
  }));
  if (!items.length) nav.append(el('p','',filter ? 'No matching sessions.' : 'Your investigations will appear here.'));
  nav.scrollTop = scroll;
}

async function historyList() {
  const version = ++historyRequest;
  if (!sessions.length) $('history').replaceChildren(...Array.from({length:4},loading));
  try {
    const data = await api.list();
    if (version !== historyRequest) return;
    sessions = data;
    const current = sessions.find(row => row.id === active?.id);
    if (current && active.previous && current.status !== active.previous) poll(active);
    drawHistory();
    $('connection').className = 'online';
    $('connection').textContent = 'Backend connected';
  } catch {
    if (version !== historyRequest) return;
    $('connection').className = 'offline';
    $('connection').textContent = 'Backend unavailable';
    if (!sessions.length) $('history').replaceChildren(el('p','','History unavailable.'),
      button('Retry','refresh',historyList,'quiet'));
    else toast('Could not refresh history');
  }
}
$('refresh').onclick = historyList;
$('search').onclick = () => {
  const field = $('filter');
  field.hidden = !field.hidden;
  $('search').setAttribute('aria-expanded',String(!field.hidden));
  if (!field.hidden) field.focus();
  else { field.value = ''; drawHistory(); }
};
$('filter').oninput = drawHistory;

function notice(message, action) {
  $('notice').hidden = !message;
  $('notice').replaceChildren(message || '');
  if (action) $('notice').append(button('Retry','refresh',action));
}

function navigate(id) {
  const hash = id ? '#session-' + id : '#new';
  if (location.hash !== hash) history.pushState(null,'',hash);
  openView(id);
}
function route() {
  const id = Number(location.hash.match(/^#session-(\d+)$/)?.[1]);
  openView(Number.isSafeInteger(id) && id > 0 ? id : null);
}
window.addEventListener('popstate',route);
document.querySelector('.skip').onclick = event => {
  event.preventDefault();
  $('workspace').focus();
};
$('new').onclick = () => {
  $('brief').reset();
  $('topic').dispatchEvent(new Event('input'));
  navigate(null);
  $('topic').focus();
};

function openView(id) {
  clearTimeout(timer);
  clearInterval(clock);
  active = {id, events:[], previous:null, retries:0};
  sidebar();
  notice('');
  $('setup').hidden = !!id;
  $('session').hidden = !id;
  $('session').replaceChildren();
  $('toast').replaceChildren();
  document.title = 'Folio | Research workspace';
  if (sessions.length) drawHistory();
  window.scrollTo(0,0);
  $('workspace').focus({preventScroll:true});
  if (id) {
    $('session').append(loading(),loading(),loading());
    poll(active);
  }
}

async function action(btn, title, run) {
  if (btn.disabled) return;
  const view = active;
  const original = [...btn.childNodes];
  btn.disabled = true;
  btn.classList.add('busy');
  btn.replaceChildren(icon('loading'),title);
  notice('');
  try {
    await run(view);
  } catch(error) {
    if (active === view) {
      notice(error.message);
      $('notice').scrollIntoView({block:'center'});
    }
    historyList();
  } finally {
    btn.replaceChildren(...original);
    btn.classList.remove('busy');
    btn.disabled = false;
    if (btn === $('start')) $('topic').oninput();
  }
}
$('topic').oninput = () => $('start').disabled = $('start').classList.contains('busy') || !$('topic').value.trim();
$('topic').oninput();
$('brief').onsubmit = event => {
  event.preventDefault();
  const topic = $('topic').value.trim();
  if (!topic) return;
  action($('start'),'Starting...',async view=>{
    const session = await api.create({topic, special_instructions:$('focus').value.trim() || null});
    if (view === active) navigate(session.id);
    historyList();
  });
};

function stepper(status) {
  const current = phases.indexOf(status === 'pending' ? 'researching' : status);
  const steps = el('ol','stepper');
  steps.ariaLabel = 'Investigation phases';
  ['Searching & Curating','Awaiting Approval','Drafting & Verifying','Completed'].forEach((name,i)=>{
    const li = el('li',i<current ? 'done' : i===current ? 'current' : '',
      el('b','',i<current ? icon('check') : String(i+1)), name);
    if (i===current) li.setAttribute('aria-current','step');
    steps.append(li);
  });
  return steps;
}

function sourceCard(s) {
  const box = el('input');
  box.type = 'checkbox';
  box.checked = true;
  box.value = s.id;
  const title = s.title || s.url;
  const tier = s.authority_tier || 'Tier 3';
  const rank = tier.match(/^Tier ([1-4])/i)?.[1] || '3';
  let domain = 'Source';
  try { domain = new URL(s.url).hostname.replace(/^www\./,''); } catch {}
  const link = external('Open source',s.url);
  if (link.href) link.append(icon('external'));
  const info = el('div','tags',badge('tier'+rank,tier),el('span','domain',domain),
    el('small','',s.publication_year || 'Year unavailable'),link);
  if (s.link_status && s.link_status !== 'ok') {
    info.append(badge('needs_review',s.link_status === 'bot_blocked' ? 'Automated access blocked' : 'Temporarily unreachable'));
  }
  return el('article','card',el('label','',box,title),info,
    el('details','',el('summary','','Preview excerpt'),el('p','',s.snippet || 'No excerpt available.')));
}

function approval(view, session, sources) {
  const form = el('form','approval');
  const list = el('div','source-list',...sources.map(sourceCard));
  const boxes = [...list.querySelectorAll('input')];
  const focus = el('textarea');
  focus.id = 'instructions';
  focus.rows = 2;
  focus.value = session.special_instructions || '';
  const focusLabel = el('label','','Writer instructions',el('span','','Optional'));
  focusLabel.htmlFor = focus.id;
  const count = el('strong');
  count.setAttribute('aria-live','polite');
  const hint = el('small');
  const approve = el('button','primary','Approve Selected & Generate Report',icon('arrow'));
  approve.type = 'submit';
  const minimum = sources[0]?.min_sources;
  const maximum = sources[0]?.max_sources;
  function sync() {
    const n = boxes.filter(i=>i.checked).length;
    count.textContent = n + ' of ' + boxes.length + ' selected';
    approve.disabled = !n || n>maximum || approve.classList.contains('busy');
    hint.textContent = !n ? 'Select at least one source.' : n > maximum ? 'Select up to ' + maximum + ' sources.'
      : n < minimum ? 'With fewer than ' + minimum + ' sources, the writer must cite each one.'
      : 'Target range \u00b7 ' + minimum + '\u2013' + maximum + ' sources';
  }
  function select(value) { for (const b of boxes) b.checked = value; sync(); }
  const reload = button('Find different sources','refresh',()=>{
    if (!confirm('Replace this selection and search for different sources?')) return;
    if (approve.classList.contains('busy')) return;
    action(reload,'Searching...',async()=>{
      await api.reload(session.id);
      if (active === view) openView(session.id);
      historyList();
    });
  });
  const legend = el('div','source-actions row',el('div','',el('h2','','Review sources'),
    el('small','',sources.length + ' curated \u00b7 ' + sources.filter(s=>/^Tier [12]/.test(s.authority_tier)).length + ' institutional or research sources')),
    el('div','actions',button('Select All',null,()=>select(true),'quiet'),button('Deselect All',null,()=>select(false),'quiet')));
  list.onchange = sync;
  const footer = el('div','selection row',el('div','',count,hint),approve);
  const controls = el('div','review-controls card',focusLabel,focus,el('div','row',reload));
  if (sources.length) form.append(legend,list,controls,footer);
  else form.append(el('p','','No sources were returned. Try another search.'),reload);
  sync();
  form.onsubmit = event=>{
    event.preventDefault();
    if (reload.disabled || approve.disabled) return;
    action(approve,'Approving...',async()=>{
      const payload = {
        approved_source_ids:boxes.filter(i=>i.checked).map(i=>Number(i.value)),
        rejected_source_ids:boxes.filter(i=>!i.checked).map(i=>Number(i.value)),
        special_instructions:focus.value.trim() || null
      };
      await api.approve(session.id,payload);
      if (active === view) openView(session.id);
      historyList();
    }).finally(sync);
  };
  return form;
}

async function monitor(view, session) {
  const {id,status} = session;
  const area = $('session');
  const label = statuses[status] || status;
  const elapsed = el('span');
  const meta = el('div','meta row',badge(status),timestamp(session.created_at),
    el('span','actions',icon('clock'),elapsed));
  const title = el('h1','',session.topic);
  meta.firstChild.setAttribute('role','status');
  title.tabIndex = -1;
  area.replaceChildren(el('div','kicker','Investigation ' + id),title,meta);
  if (status !== 'failed') area.append(stepper(status));
  document.title = session.topic + ' \u00b7 Folio';
  if (!view.previous && !$('page').inert) title.focus({preventScroll:true});
  clearInterval(clock);
  function tick() {
    const start = date(session.created_at);
    const end = ['completed','failed'].includes(status) ? date(session.completed_at) : null;
    const sec = Math.max(0,Math.floor(((end || new Date())-start)/1000));
    elapsed.textContent = start && (end || !['completed','failed'].includes(status))
      ? (end ? 'Duration ' : 'Elapsed ') + Math.floor(sec/60) + 'm ' + String(sec%60).padStart(2,'0') + 's'
      : 'Duration unavailable';
  }
  tick();
  if (status !== 'completed' && status !== 'failed') clock = setInterval(tick,1000);
  if (view.events.at(-1)?.status !== status) {
    view.events.push({status,label:new Date().toLocaleTimeString() + ' \u00b7 ' + label});
    const row = sessions.find(s=>s.id===id);
    if (row) { row.status=status; drawHistory(); }
  }
  const panel = (symbol, headline, message, ...buttons) => {
    const mark = icon(symbol);
    if (symbol === 'loading') mark.classList.add('spinner');
    area.append(el('section','status-panel card' + (status==='failed' ? ' failed' : ''),
      mark,el('h2','',headline),el('p','',message),...buttons));
  };
  if (status === 'awaiting_approval') {
    area.append(loading(),loading());
    const sources = await api.sources(id);
    if (active !== view) return;
    area.querySelectorAll('.skeleton').forEach(node=>node.remove());
    area.append(approval(view,session,sources));
  } else if (status === 'completed') {
    let body = session.final_report;
    if (!body?.trim()) {
      try { body = await (await api.artifact(id,'md')).text(); } catch { body = ''; }
      if (active !== view) return;
    }
    if (body) area.append(report({...session,final_report:body}));
    else panel('warning','Report unavailable','The saved session has no report content.',
      button('Refresh','refresh',()=>openView(id)));
  } else if (status === 'failed') {
    panel('warning','Investigation failed','The server stopped before finishing this investigation. You can restart with the same topic.',
      button('Edit brief','compass',()=>{
        navigate(null);
        $('topic').value=session.topic;
        $('focus').value=session.special_instructions || '';
        $('topic').dispatchEvent(new Event('input'));
        $('topic').focus();
      }));
  } else if (status === 'writing') {
    panel('loading','Drafting & verifying','The writer is synthesizing the approved evidence. This page updates automatically.');
    area.append(el('section','draft',el('h2','','Live document stream'),
      el('p','', 'The draft will appear here as soon as it is available.')));
  } else {
    panel('loading',status === 'pending' ? 'Preparing your investigation' : 'Searching & curating',
      'Finding relevant evidence and checking source links. You can revisit this investigation in session history.');
  }
  area.append(el('details','events',el('summary','','Execution logs'),
    el('ol','',...view.events.map(({label})=>el('li','',label)))));
  view.previous = status;
}

async function poll(view) {
  if (active !== view || view.polling) return;
  view.polling = true;
  clearTimeout(timer);
  try {
    const session = await api.get(view.id);
    if (active !== view) return;
    notice('');
    if (view.previous !== session.status) await monitor(view,session);
    if (active !== view) return;
    view.retries = 0;
    if (session.status === 'writing') {
      const draft = $('session').querySelector('.draft');
      try {
        const content = await (await api.artifact(view.id,'md')).text();
        if (active !== view) return;
        if (content && content !== view.lastDraft) {
          draft.replaceChildren(el('h2','','Live document stream'), markdown(content,false));
          view.lastDraft = content;
        }
      } catch { /* Atomic artifact creation may still be pending. */ }
    }
    if (active === view && !['completed','failed','awaiting_approval'].includes(session.status)) {
      timer = setTimeout(()=>poll(view),document.hidden ? 15000 : 4000);
    }
  } catch(error) {
    if (active !== view) return;
    if (!view.previous) $('session').querySelectorAll('.skeleton').forEach(node=>node.remove());
    const retry = ()=>openView(view.id);
    if (error.status === 404 || ++view.retries > 4) notice(error.message,retry);
    else {
      notice(error.message + ' Retrying automatically...');
      timer = setTimeout(()=>poll(view),Math.min(30000,2500 * 2**view.retries));
    }
  } finally {
    view.polling = false;
  }
}

route();
historyList();
