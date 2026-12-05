'use strict';

const one = (selector) => document.querySelector(selector);
const states = {
  awaiting_approval: '承認待ち', failed: '失敗', stopped: '停止済み',
  running: '実行中', stopping: '停止中', queued: '待機中',
  rejected: '棄却', approved: '採用済み', completed: '完了',
};
const stageNames = {
  queued: '実行待ち', preparing: '準備', workspace: '作業場所の準備',
  agent: '実装', proposal: '候補の生成', proposing: '候補の生成',
  evaluation: '独立評価', evaluating: '独立評価', evaluated: '評価済み',
  proposed: '候補を記録', agent_completed: 'Codex の実装が終了', coded: '変更をコミット',
  publishing: 'PR の作成', published: 'ドラフト PR を記録', verifying: '検証中', completed: '完了',
  manual_handoff: '担当者が引き継ぎ',
};
const scenarios = { base: '基準', downside: '下振れ', severe: '深刻' };
const attention = new Set(['awaiting_approval', 'failed', 'stopped']);
const active = new Set(['running', 'stopping']);
const runPriority = Object.keys(states);
const dateFormat = new Intl.DateTimeFormat('ja-JP', {
  month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const yen = new Intl.NumberFormat('ja-JP', { style: 'currency', currency: 'JPY', maximumFractionDigits: 2 });
const yenPrecise = new Intl.NumberFormat('ja-JP', { maximumFractionDigits: 2 });

let snapshot;
let detail;
let selectedId;
let filter = 'all';
let view = 'runs';
let scenarioId = 'base';
let listKey;
let detailKey;
let reviewKey;
let stateRequest = 0;
let detailRequest = 0;
let toastTimer;
let operatorAction;
const pending = new Set();

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== null && value !== undefined) element.textContent = value;
  return element;
}

function status(state) {
  const chip = node('span', 'status-chip', states[state] ?? '状態不明');
  if (Object.hasOwn(states, state)) chip.classList.add(state);
  return chip;
}

function timeText(value) {
  if (!value) return '–';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '–' : dateFormat.format(date);
}

function amount(value) {
  return typeof value === 'number' && Number.isFinite(value) ? yen.format(value) : '–';
}

function average(value) {
  const numeric = typeof value === 'string' && value !== '' ? Number(value) : value;
  return typeof numeric === 'number' && Number.isFinite(numeric) ? yenPrecise.format(numeric) + '円' : '–';
}

function delay(value) {
  return Number.isInteger(value) ? value + 'か月' : '–';
}

function hashLabel(value) {
  const label = node('span', 'mono', value ? String(value).slice(0, 16) : '–');
  if (value) label.title = String(value);
  return label;
}

function repoLink(value, label) {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.host !== 'github.com' || url.username || url.password) return null;
    const link = node('a', '', label);
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  } catch {
    return null;
  }
}

async function request(path, payload) {
  const options = { cache: 'no-store', signal: AbortSignal.timeout(10000) };
  if (payload !== undefined) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || '操作に失敗しました（' + response.status + '）。');
  return data;
}

function tell(message, error = false) {
  const toast = one('#toast');
  window.clearTimeout(toastTimer);
  toast.textContent = message;
  toast.classList.toggle('error', error);
  toast.hidden = false;
  toastTimer = window.setTimeout(() => { toast.hidden = true; }, error ? 9000 : 4200);
}

function formError(selector, message) {
  const element = one(selector);
  element.textContent = message || '';
  element.hidden = !message;
}

function connection(online) {
  const element = one('#connection');
  const text = online ? '接続済み' : '再接続中';
  if (element.textContent === text) return;
  element.textContent = text;
  element.classList.toggle('connected', online);
  element.classList.toggle('offline', !online);
}

function setText(selector, value) {
  const element = one(selector);
  if (element.textContent !== String(value)) element.textContent = value;
}

function route() {
  const hash = location.hash;
  if (hash === '#main') return;
  view = hash === '#review' ? 'review' : 'runs';
  one('#runs-view').hidden = view !== 'runs';
  one('#review-view').hidden = view !== 'review';
  for (const link of document.querySelectorAll('.site-nav [data-view]')) {
    if (link.dataset.view === view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (view === 'review') renderReview();
  else if (selectedId) void readDetail();
}

function filteredRuns(runs) {
  return runs.filter((run) => filter === 'all' || (filter === 'attention' ? attention.has(run.state) : run.kind === filter));
}

function renderList() {
  if (!snapshot) return;
  const runs = snapshot.runs ?? [];
  setText('#attention-count', runs.filter((run) => attention.has(run.state)).length);
  setText('#running-count', runs.filter((run) => active.has(run.state)).length);
  setText('#queued-count', runs.filter((run) => run.state === 'queued').length);
  const model = snapshot.active_model;
  setText('#active-delay', delay(model?.delay_months));
  setText('#active-version', model?.id ? String(model.id).slice(0, 24) : '');
  one('#active-version').title = model?.id ?? '';
  one('#open-rollback').disabled = !model?.previous_id;

  const shown = filteredRuns(runs).sort((a, b) => {
    const difference = runPriority.indexOf(a.state) - runPriority.indexOf(b.state);
    return difference || String(b.updated_at).localeCompare(String(a.updated_at));
  });
  const nextId = shown.find((run) => String(run.id) === selectedId)?.id ?? shown[0]?.id;
  choose(nextId === undefined ? undefined : String(nextId), false);
  const key = JSON.stringify([filter, selectedId, shown]);
  if (listKey === key) return;
  listKey = key;
  for (const button of document.querySelectorAll('[data-filter]')) {
    button.setAttribute('aria-pressed', String(button.dataset.filter === filter));
  }
  const list = one('#run-list');
  const focusedId = list.contains(document.activeElement) ? document.activeElement.dataset.run : undefined;
  const scrollTop = list.scrollTop;
  const rows = shown.map((run) => {
    const item = node('li');
    const button = node('button', 'run-button');
    button.type = 'button';
    button.dataset.run = String(run.id);
    if (button.dataset.run === selectedId) button.setAttribute('aria-current', 'true');
    const topline = node('span', 'run-topline');
    const category = run.kind === 'factory' ? 'モデル比較' : '開発';
    topline.append(node('span', 'run-kind', category), status(run.state));
    button.append(topline, node('span', 'run-title', run.title));
    if (run.message) button.append(node('span', 'run-subtitle', run.message));
    button.append(node('span', 'run-time', timeText(run.updated_at || run.created_at)));
    item.append(button);
    return item;
  });
  const emptyText = filter === 'attention' ? '判断が必要な実行はありません。' : '実行はまだありません。';
  list.replaceChildren(...(rows.length ? rows : [node('li', 'empty', emptyText)]));
  list.scrollTop = scrollTop;
  if (focusedId) [...list.querySelectorAll('[data-run]')].find((row) => row.dataset.run === focusedId)?.focus({ preventScroll: true });
}

function choose(runId, read = true) {
  if (selectedId === runId) return;
  selectedId = runId;
  detail = undefined;
  detailRequest += 1;
  renderDetail();
  if (read && runId) void readDetail();
}

function action(label, actionName, primary = false) {
  const button = node('button', 'button' + (primary ? ' primary' : ''), label);
  button.type = 'button';
  button.dataset.action = actionName;
  button.disabled = pending.has(actionName);
  return button;
}

function meta(label, value) {
  const container = node('span', '', label);
  container.append(node('strong', '', value ?? '–'));
  return container;
}

function section(title, ...content) {
  const container = node('section', 'detail-section');
  container.append(node('h3', '', title), ...content);
  return container;
}

function table(labels, rows, label) {
  const wrapper = node('div', 'table-scroll');
  wrapper.tabIndex = 0;
  wrapper.setAttribute('role', 'region');
  wrapper.setAttribute('aria-label', label);
  const content = node('table', 'data-table');
  content.setAttribute('aria-label', label);
  const head = node('thead');
  const titles = node('tr');
  for (const title of labels) {
    const cell = node('th', '', title);
    cell.scope = 'col';
    titles.append(cell);
  }
  head.append(titles);
  const body = node('tbody');
  for (const row of rows) {
    const element = node('tr');
    row.forEach((value, index) => {
      const cell = index === 0 ? node('th', 'row-header', value) : node('td');
      if (index === 0) cell.scope = 'row';
      else if (value instanceof Node) cell.append(value);
      else cell.textContent = value;
      element.append(cell);
    });
    body.append(element);
  }
  content.append(head, body);
  wrapper.append(content);
  return wrapper;
}

function modelMetric(label, model, candidate) {
  const card = node('div', 'comparison-card' + (candidate ? ' candidate' : ''));
  card.append(node('span', 'subtle', label + ' · 入金遅延 ' + delay(model?.delay_months)));
  card.append(node('strong', '', average(model?.mae_minor)), node('span', 'subtle', '月次回収額の平均絶対誤差'));
  const version = (candidate ? model?.hash : model?.id) ?? '';
  if (version) {
    const reference = node('div', 'subtle');
    reference.append(hashLabel(version));
    card.append(reference);
  }
  return card;
}

function renderComparison(result) {
  const summary = node('div', 'model-comparison');
  summary.append(modelMetric('比較時の現行版', result.baseline, false), modelMetric('候補', result.candidate, true));
  const content = [summary];
  if (result.rows?.length) {
    content.push(table(['月', '実績', '現行版の予測', '候補の予測'], result.rows.map((row) => [
      row.period, amount(row.actual_minor), amount(row.baseline_minor), amount(row.candidate_minor),
    ]), '現行版と候補の月次回収額'));
  }
  if (result.reason) content.push(node('p', 'comparison-reason', result.reason));
  if (result.candidate?.rationale) content.push(node('p', 'comparison-reason', result.candidate.rationale));
  if (result.evidence) {
    const ids = node('dl', 'evidence-list');
    ids.append(node('dt', '', '評価データ'), node('dd', 'mono', result.evidence.holdout_hash || '–'));
    ids.append(node('dt', '', '評価器'), node('dd', 'mono', result.evidence.evaluator_hash || '–'));
    content.push(disclosure('evaluation-evidence', '評価に使ったデータと評価器', ids));
  }
  return section('評価結果', ...content);
}

function checkLabel(value) {
  const key = String(value || '').toLowerCase();
  return {
    success: '成功', passing: '成功', passed: '成功', pending: '確認待ち', failure: '失敗',
    failing: '失敗', failed: '失敗', completed: '完了', queued: '待機中', in_progress: '実行中',
    cancelled: '取消済み', canceled: '取消済み', no_checks: 'チェックなし', unknown: '確認待ち',
    neutral: '中立', skipped: 'スキップ済み', stale: 'PR のコミットが更新済み', not_published: '未公開',
  }[key] ?? (key || '確認待ち');
}

function disclosure(key, label, content) {
  const details = node('details', 'disclosure');
  details.dataset.disclosure = key;
  details.append(node('summary', '', label), content);
  return details;
}

function developmentSections(run) {
  const { result = {}, payload = {}, progress = {} } = run;
  const facts = result ?? {};
  const worktree = facts.worktree ?? progress?.worktree?.path ?? progress?.worktree;
  const references = node('div', 'links');
  for (const link of [repoLink(facts.issue_url ?? payload.issue_url, 'GitHub Issue'), repoLink(facts.pr_url, 'プルリクエスト')]) {
    if (link) references.append(link);
  }
  const sections = [];
  if (references.childElementCount) sections.push(references);
  if (typeof worktree === 'string') {
    const location = node('div', 'detail-meta');
    location.append(meta('worktree', worktree));
    sections.push(location);
  }
  if (facts.pr_url || facts.checks?.length) {
    const checkList = node('ul', 'checks');
    for (const check of facts.checks ?? []) {
      const item = node('li');
      item.append(repoLink(check.url ?? check.link, check.name) ?? node('span', '', check.name));
      item.append(node('span', 'subtle', checkLabel(check.state ?? check.status)));
      checkList.append(item);
    }
    const ciSummary = node('p', 'subtle', checkLabel(facts.ci_status));
    sections.push(section('CI の結果', ciSummary, checkList));
  }
  const diff = facts.diff ?? progress?.diff;
  if (diff) sections.push(disclosure('diff', '変更差分', node('pre', 'diff', diff)));
  return sections;
}

function renderTimeline(events) {
  const timeline = node('ol', 'timeline');
  const newest = [...events].sort((a, b) => String(b.time).localeCompare(String(a.time)));
  for (const event of newest.slice(0, 24)) {
    const item = node('li');
    const summary = event.kind === 'checkpoint' ? stageNames[event.message] : null;
    item.append(node('p', '', summary || event.message || stageNames[event.kind] || states[event.kind] || event.kind));
    item.append(node('time', 'event-meta', timeText(event.time)));
    if (event.detail?.actor) item.append(node('p', 'subtle', '担当者 ' + event.detail.actor));
    if (event.kind === 'usage' && Number.isInteger(event.detail?.totalTokens)) {
      item.append(node('p', 'subtle', event.detail.totalTokens.toLocaleString('ja-JP') + ' トークン'));
    }
    timeline.append(item);
  }
  const suffix = newest.length > 24 ? '（直近24件）' : '';
  return section('実行履歴' + suffix, timeline);
}

function renderDetail() {
  const pane = one('#run-detail');
  const key = JSON.stringify([selectedId, detail, snapshot?.active_model?.run_id, [...pending]]);
  if (key === detailKey) return;
  detailKey = key;
  const open = new Set([...pane.querySelectorAll('details[open]')].map((item) => item.dataset.disclosure));
  const focused = pane.contains(document.activeElement) ? document.activeElement.dataset.action : undefined;

  if (!detail) {
    const head = node('div', 'panel-header');
    head.append(node('h2', '', '実行詳細'));
    const placeholder = selectedId ? '実行情報を取得しています。' : '実行を選ぶと詳細を表示します。';
    pane.replaceChildren(head, node('p', 'empty', placeholder));
    return;
  }
  const run = detail;
  const head = node('div', 'detail-head');
  const heading = node('div');
  heading.append(status(run.state), node('h2', '', run.title));
  if (run.message) heading.append(node('p', '', run.message));
  const actions = node('div', 'detail-actions');
  if (run.state === 'running' || run.state === 'queued') actions.append(action('停止', 'stop'));
  if (['failed', 'stopped'].includes(run.state) && (run.attempt ?? 0) < (run.max_attempts ?? 3)) {
    actions.append(action('再試行', 'retry'));
  }
  if (run.state === 'completed' && run.result?.pr_url) actions.append(action('CI を更新', 'refresh'));
  if (run.state === 'awaiting_approval' && run.result?.candidate?.hash) actions.append(action('候補を承認', 'approve', true));
  head.append(heading, actions);

  const body = node('div', 'detail-body');
  const facts = node('div', 'detail-meta');
  facts.append(meta('更新', timeText(run.updated_at)), meta('試行', (run.attempt ?? 0) + ' / ' + (run.max_attempts ?? '–')));
  if (run.kind === 'factory' && run.state === 'approved') {
    const current = String(snapshot?.active_model?.run_id) === String(run.id);
    facts.append(meta('モデルの適用状況', current ? '現在の版' : '過去に採用'));
  }
  const stage = stageNames[run.stage];
  if (stage && stage !== states[run.state]) facts.append(meta('工程', stage));
  body.append(facts);
  if (run.kind === 'development') body.append(...developmentSections(run));
  if (run.kind === 'factory' && run.result?.candidate) body.append(renderComparison(run.result));
  if (run.events?.length) body.append(renderTimeline(run.events));
  pane.replaceChildren(head, body);
  for (const item of pane.querySelectorAll('details')) item.open = open.has(item.dataset.disclosure);
  if (focused) [...actions.children].find((item) => item.dataset.action === focused)?.focus({ preventScroll: true });
}

async function readDetail() {
  const id = selectedId;
  if (!id || view !== 'runs') return;
  const started = ++detailRequest;
  try {
    const result = await request('/api/runs/' + encodeURIComponent(id));
    if (started !== detailRequest || id !== selectedId) return;
    detail = result;
    renderDetail();
  } catch (error) {
    if (started !== detailRequest || id !== selectedId || detail) return;
    one('#run-detail .empty').textContent = '実行詳細を取得できません。再接続を待っています。';
  }
}

function reviewStat(label, value) {
  const item = node('div');
  item.append(node('span', 'subtle', label), node('strong', '', amount(value)));
  return item;
}

function reviewHeader(review, shown) {
  const header = node('div', 'panel-header review-controls');
  header.append(node('h2', '', '月次返済明細'));
  const buttons = node('div', 'segments');
  buttons.setAttribute('role', 'group');
  buttons.setAttribute('aria-label', 'シナリオ');
  for (const scenario of review.scenarios) {
    const button = node('button', '', scenarios[scenario.scenario_id] ?? scenario.scenario_id);
    button.type = 'button';
    button.dataset.scenario = scenario.scenario_id;
    button.setAttribute('aria-pressed', String(scenario.scenario_id === shown.scenario_id));
    buttons.append(button);
  }
  header.append(buttons);
  return header;
}

function receivablesTable(receivables) {
  const rows = receivables.map((item) => {
    const refs = node('div', 'source-refs mono');
    refs.append(node('div', '', item.invoice_evidence_ref), node('div', '', item.contract_evidence_ref));
    const eligibility = item.eligible ? '適格' : '権利未確認';
    return [item.invoice_id, item.contract_id, item.due_on, amount(item.invoice_minor), amount(item.allocated_minor), eligibility, refs];
  });
  const columns = ['請求 ID', '契約 ID', '支払期日', '請求額', '入金充当額', '適格性', '証跡（請求・契約）'];
  return disclosure('receivables', '請求と契約の証跡', table(columns, rows, '請求と契約の証跡'));
}

function renderReview() {
  if (!snapshot) return;
  const review = snapshot.review;
  one('#download-review').disabled = !review?.scenarios?.length;
  const key = JSON.stringify([review, snapshot.review_error, scenarioId]);
  if (key === reviewKey) return;
  reviewKey = key;
  const element = one('#review-content');
  const selectedScenario = element.contains(document.activeElement) ? document.activeElement.dataset.scenario : undefined;
  const opened = new Set([...element.querySelectorAll('details[open]')].map((item) => item.dataset.disclosure));
  if (!review?.scenarios?.length) {
    element.replaceChildren(node('p', 'empty', snapshot.review_error ?? '表示できる審査資料がありません。'));
    return;
  }
  const shown = review.scenarios.find((entry) => entry.scenario_id === scenarioId) ?? review.scenarios[0];
  const rows = shown.rows ?? [];
  const facts = node('div', 'detail-meta review-meta');
  facts.append(meta('案件', review.case_id), meta('基準日', review.as_of), meta('通貨', review.currency), meta('入金遅延', delay(review.delay_months)));
  const totals = node('div', 'review-summary');
  const sum = (key) => rows.length && rows.every((row) => Number.isFinite(row[key])) ? rows.reduce((n, row) => n + row[key], 0) : undefined;
  totals.append(reviewStat('回収 CF 合計', sum('collections_minor')), reviewStat('優先支払い合計', sum('senior_paid_minor')), reviewStat('最終月の劣後未払', rows.at(-1)?.junior_unpaid_minor));
  const data = table(['月', '回収 CF', '準備金取崩', '優先費用', '優先支払い', '劣後支払い', '準備金補充', '残余', '劣後未払', '月末準備金', 'DSCR'], rows.map((row) => [
    row.period, amount(row.collections_minor), amount(row.reserve_draw_minor), amount(row.fees_paid_minor),
    amount(row.senior_paid_minor), amount(row.junior_paid_minor), amount(row.reserve_funding_minor),
    amount(row.residual_minor), node('span', row.junior_unpaid_minor > 0 ? 'arrears-value' : '', amount(row.junior_unpaid_minor)),
    amount(row.reserve_ending_minor), row.dscr ?? '–',
  ]), '月次返済明細 ' + (scenarios[shown.scenario_id] ?? shown.scenario_id));
  const ids = node('dl', 'evidence-list');
  ids.append(node('dt', '', '資産スナップショット'), node('dd', 'mono', review.asset_snapshot?.snapshot_id ?? '–'));
  ids.append(node('dt', '', '入力ハッシュ'), node('dd', 'mono', review.input_hash ?? '–'));
  ids.append(node('dt', '', '審査資料ハッシュ'), node('dd', 'mono', review.package_hash ?? '–'));
  const trace = node('div', 'review-trace');
  if (review.asset_snapshot?.receivables?.length) trace.append(receivablesTable(review.asset_snapshot.receivables));
  trace.append(disclosure('review-package', '審査資料の識別情報', ids));
  for (const item of trace.children) item.open = opened.has(item.dataset.disclosure);
  element.replaceChildren(reviewHeader(review, shown), facts, totals, data, trace);
  if (selectedScenario) [...element.querySelectorAll('[data-scenario]')].find((item) => item.dataset.scenario === selectedScenario)?.focus({ preventScroll: true });
}

function downloadReview() {
  const review = snapshot?.review;
  if (!review?.scenarios?.length) return;
  const fileName = String(review.case_id).replace(/[^a-z0-9_-]+/gi, '-') || 'review';
  const blob = new Blob([JSON.stringify(review, null, 2) + '\n'], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = node('a');
  link.href = url;
  link.download = fileName + '-' + String(review.package_hash).slice(0, 12) + '.json';
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function refreshState() {
  const started = ++stateRequest;
  try {
    const result = await request('/api/state');
    if (started !== stateRequest) return;
    snapshot = result;
    connection(true);
    renderList();
    if (view === 'review') renderReview();
    else await readDetail();
  } catch {
    if (started !== stateRequest) return;
    connection(false);
    if (!snapshot) one('#run-list .empty').textContent = '接続を確認しています。';
  }
}

async function poll() {
  await refreshState();
  window.setTimeout(poll, 3500);
}

function setFilter(value) {
  filter = value;
  renderList();
  void readDetail();
}

function showOperator(options) {
  operatorAction = options;
  setText('#operator-title', options.title);
  setText('#operator-context', options.context);
  setText('#operator-submit', options.label);
  formError('#operator-error');
  one('#operator-dialog').showModal();
  one('#operator-name').focus();
}

async function runAction(name) {
  const run = detail;
  if (!run || pending.has(name)) return;
  const url = '/api/runs/' + encodeURIComponent(run.id) + '/' + name;
  if (name === 'approve') {
    const candidate = run.result?.candidate;
    if (!candidate?.hash) return;
    showOperator({
      url, payload: { candidate_hash: candidate.hash }, title: '候補を承認', label: '承認する',
      context: '入金遅延 ' + delay(candidate.delay_months) + 'の候補を模擬案件に適用します。',
      success: '候補を採用しました。',
    });
    return;
  }
  pending.add(name);
  renderDetail();
  try {
    await request(url, {});
    tell({ stop: '停止を受け付けました。', retry: '再試行を登録しました。', refresh: 'CI の結果を更新しました。' }[name]);
    await refreshState();
  } catch (error) {
    tell(error.message, true);
  } finally {
    pending.delete(name);
    renderDetail();
  }
}

window.addEventListener('hashchange', route);
route();

one('#run-filters').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-filter]');
  if (button) setFilter(button.dataset.filter);
});
one('[data-summary-filter]').addEventListener('click', () => {
  setFilter('attention');
  one('[data-filter="attention"]').focus();
});
one('#run-list').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-run]');
  if (!button) return;
  choose(button.dataset.run);
  renderList();
});
one('#run-detail').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-action]');
  if (button) void runAction(button.dataset.action);
});
one('#review-content').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-scenario]');
  if (!button) return;
  scenarioId = button.dataset.scenario;
  renderReview();
});
one('#download-review').addEventListener('click', downloadReview);

for (const button of document.querySelectorAll('[data-dismiss]')) {
  button.addEventListener('click', () => document.getElementById(button.dataset.dismiss).close());
}

one('#open-comparison').addEventListener('click', () => {
  formError('#comparison-error');
  one('#compare-dialog').showModal();
});
one('#comparison-source').addEventListener('change', (event) => {
  const manual = event.target.value === 'manual';
  one('#delay-field').hidden = !manual;
  one('#delay-months').disabled = !manual;
});
one('#compare-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = event.submitter ?? one('#compare-form [type="submit"]');
  if (button.disabled) return;
  button.disabled = true;
  formError('#comparison-error');
  try {
    const input = one('#delay-months');
    const queued = await request('/api/factory', input.disabled ? {} : { delay_months: input.valueAsNumber });
    one('#compare-dialog').close();
    filter = 'all';
    if (queued.id) choose(String(queued.id), false);
    tell('モデル比較を登録しました。');
    await refreshState();
  } catch (error) {
    formError('#comparison-error', error.message);
  } finally {
    button.disabled = false;
  }
});
one('#open-rollback').addEventListener('click', () => {
  const model = snapshot?.active_model;
  if (!model?.previous_id) return;
  showOperator({
    url: '/api/model/rollback', payload: { expected_version: model.id }, title: 'モデルを前の版に戻す', label: '前の版に戻す',
    context: '模擬案件のモデルを版 ' + String(model.previous_id).slice(0, 24) + ' に戻します。',
    success: 'モデルを前の版に戻しました。',
  });
});
one('#operator-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = one('#operator-submit');
  const operation = operatorAction;
  if (button.disabled || !operation) return;
  const actor = one('#operator-name').value.trim();
  if (!actor) {
    formError('#operator-error', '担当者名を入力してください。');
    return;
  }
  button.disabled = true;
  formError('#operator-error');
  try {
    await request(operation.url, { ...operation.payload, actor });
    one('#operator-dialog').close();
    tell(operation.success);
    await refreshState();
  } catch (error) {
    formError('#operator-error', error.message);
  } finally {
    button.disabled = false;
  }
});

void poll();
