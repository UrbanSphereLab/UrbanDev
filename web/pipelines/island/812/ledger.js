// Reports are read-only. Keep control runs, model receipts and the selected
// resident's event history in separate views, even when ids coincide.
const axes = [
  ['livelihood', '生计', 25], ['joint', '协作', 35], ['trade', '贸易', 15],
  ['resilience', '防潮', 15], ['reach', '服务范围', 10], ['penalties', '违约扣分', 12]
];
const labels = new Map(Object.entries({
  buy: '采购', sell: '跨区售货', signed: '联单签约', delivery: '共同交付',
  fortified: '联合防潮', move: '转区', wait: '等候', work: '临工', flood: '受灾',
  unmatched: '防潮未配对', outbid: '未中标', rationed: '配额用尽', missing: '缺测',
  invalid: '无效选择', refund: '退回保证金', rush: '改接私单', default: '违约'
}));
const number = x => Number.isFinite(x) ? x.toFixed(2) : '—';
const role = p => p.role === 'maker' ? '工匠' : '配送员';
const pct = (n, total) => total ? (100 * n / total).toFixed(1) + '%' : '—';

function el(tag, cls = '', text = null) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
function button(label, fn) {
  const b = el('button', '', label);
  b.type = 'button';
  b.onclick = fn;
  return b;
}
function dropdown(label, choices) {
  const node = el('select');
  node.setAttribute('aria-label', label);
  for (const [value, title] of choices) node.add(new Option(title, value));
  return node;
}
function title(id, live) {
  if (live) return id;
  const names = new Map([['balanced', '均衡'], ['trade', '贸易'], ['passive', '观望']]);
  const [type, num] = id.split('-');
  return names.has(type) ? names.get(type) + ' ' + num : id;
}
function usable(report, live, city) {
  return report?.modelEvidence === live && report.seed === city.seed &&
    report.round <= report.rounds && report.round >= 0 &&
    report.models?.length && report.agents?.length && Array.isArray(report.events);
}
function axisWidth(node, x, limit) {
  const width = Number.isFinite(x) ? Math.min(100, Math.abs(x) / limit * 100) : 0;
  node.style.setProperty('--value', width + '%');
}
function compare(wrap, report, replay) {
  const panel = el('aside', 'score-panel');
  const body = el('div', 'results-body');
  const track = el('div', 'track-table');
  track.tabIndex = 0;
  track.setAttribute('role', 'region');
  track.setAttribute('aria-label', '离线策略各组均分');
  const table = el('table');
  const rows = [...report.models].sort((a,b) => b.score - a.score);
  const select = dropdown('选择离线策略', rows.map(m => [m.model, title(m.model, false)]));
  const score = el('strong');
  const measures = el('div', 'measures');
  const summary = el('div', 'policy-summary');
  const selected = el('div', 'selected-policy');
  const note = el('p');
  const buttons = new Map();
  summary.append(select, score);
  selected.append(summary, measures);
  panel.append(el('h3', '', '离线组均分'), selected);
  const head = table.createTHead().insertRow();
  for (const label of ['策略组', '均分', ...axes.map(a => a[1]), '完整席位']) {
    const th = el('th', '', label);
    th.scope = 'col';
    head.append(th);
  }
  const tbody = table.createTBody();
  for (const row of rows) {
    const agents = report.agents.filter(a => a.model === row.model);
    const complete = agents.filter(a => a.dimensions);
    const values = axes.map(([key]) => complete.length === agents.length && agents.length ?
      complete.reduce((sum,a) => sum+a.dimensions[key],0) / agents.length : null);
    function choose() {
      select.value = row.model;
      score.textContent = number(row.score);
      for (const [key,b] of buttons) b.setAttribute('aria-pressed', String(key === row.model));
      measures.replaceChildren();
      axes.forEach(([,name,max],i) => {
        const bar = el('div');
        bar.append(el('span', '', name), el('i'), el('b', '', number(values[i])));
        axisWidth(bar, values[i], max);
        measures.append(bar);
      });
      const tally = key => agents.reduce((total,a) => total + a[key], 0);
      note.textContent = `${title(row.model,false)} 组共交付 ${tally('deliveries')} 人次，跨区售货 ${tally('sales')} 笔，参与防潮 ${tally('works')} 人次，违约 ${tally('defaults')} 次。在下方账本选择居民可核对每个班次。`;
      replay.group(row.model);
    }
    const tr = tbody.insertRow();
    const th = el('th');
    th.scope = 'row';
    const b = button(title(row.model,false), choose);
    buttons.set(row.model,b);
    th.append(b);
    tr.append(th,el('td','',number(row.score)));
    values.forEach((v,i) => {
      const cell = el('td','component',number(v));
      axisWidth(cell,v,axes[i][2]);
      tr.append(cell);
    });
    tr.append(el('td','',complete.length + '/' + row.seats));
  }
  track.append(table);
  body.append(track,note);
  wrap.replaceChildren(panel,body);
  select.onchange = () => buttons.get(select.value).click();
  buttons.get(rows[0].model).click();
}

function describe(e, district) {
  const name = labels.get(e.kind) || e.kind;
  const detail = {
    buy: () => `支出 ${e.price}`, sell: () => `${district(e.source)} 进货 · 收入 ${e.price}`,
    signed: () => `押金 ${e.locked} · 报价 ${e.fee}`,
    delivery: () => `收入 ${e.fee} · 退回押金`, fortified: () => `出资 ${e.fee}`,
    move: () => `从${district(e.origin)}出发 · 车费 ${e.fare}`,
    work: () => `收入 ${e.wage}`, rush: () => `收入 ${e.fee}`,
    default: () => `没收押金 ${e.forfeited}`, flood: () => `损失 ${e.loss}`,
    rationed: () => e.intent === 'buy' ? '未能进货' : '未能售出'
  };
  return Object.hasOwn(detail,e.kind) ? name + ' · ' + detail[e.kind]() : name;
}

function residents(root, report, city, live) {
  const district = id => city.districts.find(d => d.id === id)?.name || '未知地区';
  const people = new Map(report.agents.map(p => [p.id,p]));
  const histories = new Map(report.agents.map(p => [p.id,[]]));
  const contracts = new Map();
  for (const e of report.events) {
    histories.get(e.actor)?.push(e);
    if (e.ref) {
      if (!contracts.has(e.ref)) contracts.set(e.ref,[]);
      contracts.get(e.ref).push(e);
    }
  }
  const section = el('section','shift-book');
  section.dataset.ledger = live ? 'live' : 'offline';
  const toolbar = el('div','shift-tools');
  const model = dropdown(live ? '选择模型' : '筛选策略组',
    [['',live ? '全部模型' : '全部策略组'], ...report.models.map(m => [m.model,title(m.model,live)])]);
  const query = el('input');
  query.type = 'search';
  query.placeholder = '居民编号、街区、合同号';
  query.setAttribute('aria-label',query.placeholder);
  const actor = dropdown('查看居民',[]);
  const content = el('div','shift-history');
  const stats = el('div','shift-stats');
  const log = el('div','shift-log');
  const contract = el('div','shift-contract');
  const replay = el('div','shift-replay');
  const result = el('span','shift-count');
  result.setAttribute('role','status');
  toolbar.append(el('h3','',live ? '模型居民账本' : '脚本居民账本'),model,query,actor,result);
  replay.append(log,contract);
  content.append(stats,replay);
  section.append(toolbar,content);
  root.append(section);
  let current;
  const groupName = p => title(p.model,live);
  function show(p, focus) {
    current = p;
    actor.value = p.id;
    const info = [`${groupName(p)} · ${p.id} ${role(p)}`, `得分 ${number(p.score)}`,
      `余额 ${p.cash}`, `信用 ${p.trust}`, `有效行动 ${p.valid}/${report.round}`];
    stats.replaceChildren(...info.map(s => el('span','',s)));
    const history = histories.get(p.id);
    const buttons = new Map();
    function select(e) {
      for (const [event,b] of buttons) b.setAttribute('aria-pressed', String(event === e));
      contract.replaceChildren(el('strong','', e.ref ? '合同 ' + e.ref : `第 ${e.round} 班 · ${district(e.district)} ${e.site}`));
      const entries = e.ref ? contracts.get(e.ref) : history.filter(r => r.round === e.round);
      for (const row of entries) {
        const item = el('div','shift-line');
        const who = people.get(row.actor);
        const label = who ? `${who.id} · ${groupName(who)} ${role(who)}` : row.actor;
        const whoLink = who && who !== p ? button(label, () => jump(row)) : el('b','',label);
        item.append(el('small','',`第 ${row.round} 班 · ${district(row.district)} ${row.site}`), whoLink,
                    el('span','',describe(row,district)));
        contract.append(item);
      }
      if (e.ref) contract.append(el('small','','点另一位签约居民查看对方账本'));
      else contract.append(el('small','','班次结束另扣 2 元租金。位置为市场落点。'));
    }
    log.replaceChildren();
    for (const e of history) {
      const b = button('', () => select(e));
      b.append(el('small','',`第 ${e.round} 班`), el('span','',district(e.district)),
               el('b','',labels.get(e.kind) || e.kind), el('span','',e.ref || e.site));
      buttons.set(e,b);
      log.append(b);
    }
    const selected = focus || history.find(e => e.ref) || history[0];
    if (selected) {
      select(selected);
      const target = buttons.get(selected);
      log.scrollTop = Math.max(0,target.offsetTop - log.clientHeight/3);
    } else contract.replaceChildren(el('span','','尚无班次事件'));
  }
  function filter(person, focus) {
    const term = query.value.trim().toLowerCase();
    const rows = report.agents.filter(p => (!model.value || p.model === model.value) &&
      (!term || [p.id, role(p), p.model, groupName(p), district(p.home), district(p.district),
        ...histories.get(p.id).map(e => [district(e.district), e.site,e.ref,e.peer].join(' '))]
        .some(s => s.toLowerCase().includes(term))));
    result.textContent = rows.length + ' 人';
    actor.replaceChildren(...rows.map(p => new Option(`${p.id} · ${role(p)} · ${district(p.home)}`, p.id)));
    content.hidden = !rows.length;
    actor.disabled = !rows.length;
    if (rows.length) show(rows.includes(person) ? person : rows[0],focus);
  }
  function jump(event) {
    const p = people.get(event.actor);
    if (!p) return;
    model.value = p.model;
    query.value = '';
    filter(p,event);
    section.scrollIntoView({block:'start'});
  }
  actor.onchange = () => show(people.get(actor.value));
  model.onchange = () => filter();
  query.oninput = () => filter(current);
  filter();
  return {jump,group(id,scroll=false) {
    model.value = id;
    query.value = '';
    filter();
    if (scroll) section.scrollIntoView({block:'start'});
  }};
}

function evaluation(root, report, replay) {
  const valid = report.models.reduce((n,m) => n + m.valid, 0);
  const expected = report.models.reduce((n,m) => n + m.expected, 0);
  const qualified = report.models.filter(m => Number.isFinite(m.score)).length;
  const calls = Number.isInteger(report.responses) && Number.isInteger(report.requests) ?
    `有效响应 ${report.responses}/${report.requests} 次。每次响应至少包含一位居民的有效行动。` : '';
  const summary = el('p','',`已结算 ${report.round}/${report.rounds} 班，${report.agents.length} 位居民共提交 ${valid}/${expected} 个有效行动。${calls}全程完整的队伍有 ${qualified} 支，至少两支才排名。缺测保留空分。`);
  const track = el('div','model-track');
  track.setAttribute('aria-label','模型覆盖率与结算结果');
  track.tabIndex = 0;
  const table = el('table');
  const head = table.createTHead().insertRow();
  for (const label of ['模型 · 查看居民','名次','均分','有效行动','覆盖率','全程有效席位','交付人次','违约次数']) {
    const th = el('th','',label);
    th.scope = 'col';
    head.append(th);
  }
  const tbody = table.createTBody();
  const rows = [...report.models].sort((a,b) => (b.score ?? -1)-(a.score ?? -1));
  for (const m of rows) {
    const group = report.agents.filter(p => p.model === m.model);
    const complete = group.filter(p => p.valid === report.rounds).length;
    const tr = tbody.insertRow();
    const th = el('th');
    th.scope = 'row';
    th.append(button(m.model, () => replay.group(m.model,true)));
    tr.append(th);
    for (const value of [m.rank ?? '—', number(m.score), `${m.valid}/${m.expected}`,
        pct(m.valid,m.expected), `${complete}/${m.seats}`,
        group.reduce((n,p) => n+p.deliveries,0), group.reduce((n,p) => n+p.defaults,0)]) {
      tr.append(el('td','',value));
    }
  }
  track.append(table);
  root.prepend(summary,track);
}

let onTask;
export function ledger(offline, live, city) {
  const scores = document.querySelector('#scores');
  const wrap = scores.querySelector('.comparison');
  const evaluationRoot = document.querySelector('#evaluation');
  const title = evaluationRoot.querySelector('.section-title');
  evaluationRoot.replaceChildren(title);
  scores.querySelector('.shift-book')?.remove();
  const sources = [];
  if (usable(offline,false,city)) {
    const replay = residents(scores,offline,city,false);
    compare(wrap,offline,replay);
    sources.push([offline,replay]);
  } else wrap.replaceChildren(el('p','','本岛的离线对照尚不可用。'));
  if (usable(live,true,city) && !(offline?.cityHash && live.cityHash !== offline.cityHash)) {
    const view = el('div','model-view');
    evaluationRoot.append(view);
    const replay = residents(view,live,city,true);
    evaluation(view,live,replay);
    sources.unshift([live,replay]);
  } else {
    evaluationRoot.append(el('p','',live ?
      '当前回执与本岛评测不匹配，已暂停展示。' :
      '尚未收到本岛的模型评测回执。接入后将显示各模型的有效响应、行动覆盖率和逐班账本。'));
  }
  if (onTask) document.removeEventListener('island-task',onTask);
  onTask = ({detail}) => {
    if (!['delivery','sell','fortified'].includes(detail)) return;
    for (const [report,replay] of sources) {
      const event = report.events.find(e => e.kind === detail);
      if (event) {
        replay.jump(event);
        return;
      }
    }
    scores.scrollIntoView({block:'start'});
  };
  document.addEventListener('island-task',onTask);
}
