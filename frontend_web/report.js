import {api} from './api.js';
import {el, external, button, badge, toast, download, icon} from './ui.js';

// Build only known elements. HTML in a report is displayed as literal text.
function inline(node, value, refs = false) {
  const token = /\x60([^`]+)\x60|\[([^\]]+)\]\((https?:\/\/[^\s]+)\)|\[(\d+(?:\s*,\s*\d+)*)\]|\*\*([^*]+)\*\*|\*([^*]+)\*/gi;
  let cursor = 0;
  for (const m of value.matchAll(token)) {
    node.append(value.slice(cursor, m.index));
    if (m[1]) node.append(el('code', '', m[1]));
    else if (m[2]) node.append(external(m[2], m[3]));
    else if (m[4]) {
      for (const n of m[4].split(/,\s*/)) {
        const link = el('a', 'cite', '[' + n + ']');
        link.href = '#ref-' + n;
        link.onclick = event => {
          event.preventDefault();
          const ref = document.getElementById('ref-' + n);
          ref?.focus({preventScroll:true});
          ref?.scrollIntoView({block:'center'});
        };
        link.ariaLabel = 'Reference ' + n;
        node.append(link);
      }
    } else if (m[5]) node.append(inline(el('strong'), m[5]));
    else node.append(el('em', '', m[6]));
    cursor = m.index + m[0].length;
  }
  node.append(value.slice(cursor));
  return node;
}

const cells = line => line.replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g,'|'));

export function markdown(content, skipTitle = true) {
  const article = el('article', 'paper');
  const lines = content.trim().split(/\r?\n/).map(s => s.trim());
  let references = false;
  let list, para;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line) { list = para = null; continue; }
    const heading = line.match(/^(#{1,6})\s+(.+)/);
    const item = line.match(/^(?:(\d+)\.|[*+-])\s+(.+)/);
    if (heading) {
      if (skipTitle && !i && heading[1] === '#') continue;
      references = /^references\s*$/i.test(heading[2]);
      article.append(inline(el('h' + Math.max(2, heading[1].length)), heading[2]));
    } else if (line.startsWith('```')) {
      const code = [];
      while (++i < lines.length && !lines[i].startsWith('```')) code.push(lines[i]);
      article.append(el('pre', '', el('code', '', code.join('\n'))));
    } else if (line.includes('|') && /^\|?\s*:?-{2,}:?\s*\|/.test(lines[i+1] || '')) {
      const table = el('table');
      const head = table.createTHead().insertRow();
      for (const label of cells(line)) {
        const th = inline(el('th'), label);
        th.scope = 'col';
        head.append(th);
      }
      const body = table.createTBody();
      i++;
      while (lines[i+1]?.includes('|')) {
        const row = body.insertRow();
        for (const cell of cells(lines[++i])) inline(row.insertCell(), cell);
      }
      const scroll = el('div', 'table-scroll', table);
      scroll.tabIndex = 0;
      scroll.setAttribute('role','region');
      scroll.ariaLabel = 'Comparison table';
      article.append(scroll);
    } else if (item) {
      const tag = item[1] ? 'ol' : 'ul';
      if (list?.localName !== tag) {
        list = el(tag, references ? 'references' : '');
        article.append(list);
      }
      const li = inline(el('li'), item[2]);
      if (references && item[1]) {
        li.id = 'ref-' + item[1];
        li.value = Number(item[1]);
        li.tabIndex = -1;
      }
      list.append(li);
      para = null;
      continue;
    } else if (/^---+$/.test(line)) article.append(el('hr'));
    else if (/^>\s*/.test(line)) article.append(inline(el('blockquote'), line.slice(1)));
    else {
      if (!para) { para = el('p'); article.append(para); }
      else para.append(' ');
      inline(para,line);
      list = null;
      continue;
    }
    list = para = null;
  }
  return article;
}

function verification(id, review = {}) {
  const {score, review_status:status = 'review_unavailable', flagged_claims:claims = [], diagnostics:d = {}} = review;
  const label = {completed:'Review completed', needs_review:'Needs review'}[status] || 'Review unavailable';
  const summary = el('summary','',icon('shield'),el('strong','','Semantic Claim Verification'),badge(status,label));
  if (typeof score === 'number') summary.append(el('b','',score + '/10'));
  const panel = el('details','verification card',summary);
  if (review.message) panel.append(el('p','',review.message));
  const counts = [['Initial warnings',d.initial_warnings],['Repair targets',d.repair_targets],
    ['Final warnings',d.final_warnings],['Failed attempts',d.failed_attempts]];
  const stats = el('dl','metrics');
  for (const [name, rows] of counts) stats.append(el('div','',el('dt','',name),el('dd','',rows?.length ?? 0)));
  if (Object.keys(d).length) panel.append(stats);
  panel.append(el('h3','', 'Findings (' + claims.length + ')'));
  for (const [index, f] of claims.entries()) {
    const caption = f.cited_source ? 'Source [' + f.cited_source + ']' : 'Uncited claim';
    const title = (f.check_type || 'evidence check').replaceAll('_',' ');
    const finding = el('details','finding',el('summary','', (index+1) + '. ' + caption + ' \u00b7 ' + title),
      el('p','',f.issue || 'Check this claim against the source.'));
    if (f.sentence) finding.append(el('blockquote','',f.sentence));
    if (f.evidence_excerpt) finding.append(el('small','','Approved excerpt'),el('p','',f.evidence_excerpt));
    panel.append(finding);
  }
  const meta = {review_status:status,score,finding_count:review.finding_count ?? claims.length,diagnostics:d};
  panel.append(el('details','diagnostics',el('summary','','Technical diagnostics JSON'),
    el('pre','', JSON.stringify(d,null,2))),
    button('Download review metadata','download',()=>download(
      new Blob([JSON.stringify(meta,null,2)],{type:'application/json'}),'session_' + id + '_review.json')));
  return panel;
}

function metric(label, value) {
  return el('div','',el('dt','',label),el('dd','',value));
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('Report copied');
  } catch {
    const field = el('textarea','clipboard');
    document.body.append(field);
    field.value = text;
    field.select();
    try { toast(document.execCommand('copy') ? 'Report copied' : 'Copy unavailable. Download Markdown to save the report.'); }
    finally { field.remove(); }
  }
}

export async function exportFile(id, type, btn) {
  btn.disabled = true;
  try {
    const file = type === 'pdf' ? await api.pdf(id) : await api.artifact(id, type);
    if (!file.size || file.type.includes('text/html')) throw new Error('Missing export');
    download(file,'session_' + id + '.' + type);
  } catch { toast(type + ' export unavailable for this session.'); }
  finally { btn.disabled = false; }
}

export function report(session) {
  const {id,final_report:body,integrity_metrics:m,claim_verification:review} = session;
  const wrapper = el('div','report');
  if (m) wrapper.append(el('dl','metrics card',
    metric('Grounding check', m.grounding_status || '-'),
    metric('Citation coverage',m.sections_cited + '/' + m.total_sections + ' (' + m.citation_coverage_pct + '%)'),
    metric('Verified sources',m.verified_sources_count + '/' + m.total_approved_sources + ' URLs'),
    metric('Body word count',m.body_word_count?.toLocaleString() ?? '-')));
  wrapper.append(verification(id,review || {}));
  const actions = el('div','actions downloads',
    button('Markdown (.md)','download',()=>download(new Blob([body],{type:'text/markdown;charset=utf-8'}),'session_' + id + '.md')),
    button('BibTeX (.bib)','download',e=>exportFile(id,'bib',e.currentTarget)),
    button('PDF','download',e=>exportFile(id,'pdf',e.currentTarget)),
    button('Copy Report','copy',()=>copy(body),'quiet'));
  for (const btn of actions.children) {
    if (btn.textContent !== 'Copy Report') btn.ariaLabel = 'Download ' + btn.textContent;
  }
  wrapper.append(actions,markdown(body));
  return wrapper;
}
