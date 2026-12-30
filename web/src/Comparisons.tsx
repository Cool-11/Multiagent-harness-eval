import { useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowRight, Check, GitCompareArrows, Play, ShieldCheck } from 'lucide-react';
import type { components } from '../../api/client';
import { fmt, useQuery } from './api';

type Schemas = components['schemas'];
type Comparison = Schemas['Comparison'];
type Slot = NonNullable<Comparison['report']>['slots'][number];
const base = '/api/v1/comparisons';
const names = { codex: 'Codex', dsh: 'DeepSeek Harness', pi: 'Pi', opencode: 'OpenCode', claude: 'Claude Code' };
const statuses = {
  running: '执行中', queued: '排队中', completed: '已完成', partial: '部分完成',
  needs_review: '待核对', blocked: '预算拦截', unavailable: '启动失败', incomplete: '交付不完整',
  timeout: '运行超时', paused: '已暂停', scored: '已评分', verification_error: '评分异常',
};
const labels: Record<string, string> = {
  system: '系统提示', tools: '工具权限', protocol: '请求协议', unknown: '部分配置未知',
  request: '模型请求已预留', response: '模拟响应已结算', terminal: 'CLI 正常结束',
  tool_result: '收到工具结果', artifact: '收集 regex.txt', scored: '独立评分完成',
  verification_error: '评分器未返回有效结果',
};
const pending = 'harness.comparison.pending';
const active = (row: Comparison) => ['queued', 'running'].includes(row.status);

export function CompareForm() {
  const navigate = useNavigate();
  const { data, error, refresh } = useQuery<Schemas['ComparisonOptions']>(base + '/options');
  const [chosen, select] = useState<Slot['id'][]>(['codex', 'dsh']);
  const [budget, setBudget] = useState('30000');
  const [busy, setBusy] = useState(false);
  const [warning, warn] = useState('');
  const lock = useRef(false);
  if (!data) return <p>{error || '正在检查本机环境…'} {error && <button onClick={refresh}>重试</button>}</p>;
  const agents = data.agents.filter(a => chosen.includes(a.id));
  const cost = agents.length * 4000;
  const valid = agents.length >= 2 && data.available && /^\d+$/.test(budget) && Number(budget) <= 1000000;
  async function submit() {
    if (lock.current || !valid) return;
    lock.current = true;
    setBusy(true);
    warn('');
    try {
      const body = JSON.stringify({ agents: agents.map(a => a.id), budget_micro_cny: Number(budget) });
      const old = JSON.parse(sessionStorage.getItem(pending) ?? 'null');
      const key = old?.body === body ? old.key : crypto.randomUUID();
      sessionStorage.setItem(pending, JSON.stringify({ body, key }));
      const res = await fetch(base, { method: 'POST', body,
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key } });
      if (res.status === 400 || res.status === 409) {
        sessionStorage.removeItem(pending);
        warn('配置不可用或提交冲突，请刷新后核对。');
        return;
      }
      if (res.status !== 202) throw Error();
      const { id } = await res.json();
      sessionStorage.removeItem(pending);
      navigate('/comparisons/' + id);
    } catch { warn('提交结果未确认，使用相同配置重试将复用请求编号。'); }
    finally { lock.current = false; setBusy(false); }
  }
  return <>
    <div className="mast between">
      <div><h1>多 Agent 横评</h1><p className="muted">同一道题，逐场独立运行。检查工具调用、文件交付与判分证据。</p></div>
      <form className="lookup line" onSubmit={e => {
        e.preventDefault();
        const id = String(new FormData(e.currentTarget).get('id')).trim();
        if (id) navigate('/comparisons/' + encodeURIComponent(id));
      }}>
        <input name="id" aria-label="横评编号" placeholder="粘贴横评编号" required /><button>打开横评</button>
      </form>
    </div>
    <div className="grid compare">
      <section className="panel pad">
        <div className="between"><h2 className="line"><GitCompareArrows /> 选择 Agent</h2>
          <button disabled={busy || !data.available} onClick={() => select(agents.length === data.agents.length
            ? ['codex', 'dsh'] : data.agents.map(a => a.id))}>{agents.length === data.agents.length ? '恢复默认' : '全选'}</button>
        </div>
        {!data.available && <div className="notice">本机 Docker 未就绪或缺少 harness-eval:6a 镜像。<button onClick={refresh}>重新检查</button></div>}
        {data.agents.map(a => <label className="option between" key={a.id}>
          <span className="line">
            <input type="checkbox" disabled={busy || !data.available} checked={chosen.includes(a.id)}
              onChange={e => select(e.target.checked ? [...chosen, a.id] : chosen.filter(id => id !== a.id))} />
            <strong>{names[a.id]}</strong><small>{a.version}</small>
          </span><code>{a.protocol}</code>
        </label>)}
        <p className="muted">至少选择两款，按列表顺序串行执行。</p>
      </section>
      <section className="panel pad stack">
        <h2 className="between">计划预览 <small>{agents.length} 场 · 每款 1 轮</small></h2>
        <div className="compare-task">
          <strong>{data.task} · 本地样本</strong>
          <p>将匹配指定日期的表达式写入 regex.txt，由独立检查器验证。</p>
          <code>{data.model}</code>
        </div>
        <label>批次模拟预算（微元）
          <input type="number" min="0" max="1000000" value={budget} disabled={busy}
            onChange={e => setBudget(e.target.value)} />
        </label>
        <div><div className="between"><span>每场最多 2 次请求 · 60 秒</span><strong>实付 ¥0</strong></div>
          <p className="muted">每次预留 4,000，响应后结算 2,000。全部完成需预算至少 {fmt(cost + 2000)} 微元。</p>
          {Number(budget) < cost + 2000 && <p className="warn">预算不足时会拦截后续请求，未评分场次单列。</p>}
        </div>
        <p className="line muted"><ShieldCheck /> 断网容器 · 固定模拟响应 · 仅验证接入</p>
        {warning && <p role="alert" className="bad">{warning}</p>}
        <button className="primary" disabled={!valid || busy} onClick={submit}><Play />{busy ? '正在提交' : '创建横评'}</button>
      </section>
    </div>
  </>;
}

function Evidence({ id, slot }: { id: string; slot: Slot }) {
  const { data, error, refresh } = useQuery<Schemas['ComparisonTimeline']>(
    base + '/' + id + '/slots/' + slot.ordinal + '/timeline');
  return <section className="panel pad stack evidence" aria-label="交付证据">
    <h2>{names[slot.id]} · 交付证据</h2>
    <div className="between"><span>{slot.protocol} · {slot.version}</span><strong>{statuses[slot.state]}</strong></div>
    <div>
      <strong>本地双行检查器 v1</strong>
      <p>{slot.score === null ? '无有效判分结果' : slot.score ? '仅提取目标行日期，验证通过。' : '提取结果与预期不符。'}</p>
    </div>
    {slot.artifact_sha256 && <div><small>regex.txt · SHA-256</small><div className="mono">{slot.artifact_sha256}</div></div>}
    <div><h3>执行时间线</h3>
      {error ? <button onClick={refresh}>重试查询</button> : !data ? '加载中…' : !data.available ?
        <p className="muted">轨迹不可用</p> :
        <ol>{data.events.map((e, i) => <li key={i} className="line"><Check />{labels[e]}</li>)}</ol>}
    </div>
  </section>;
}

export function ComparisonPage() {
  const id = useParams().id!;
  const [query, change] = useSearchParams();
  const { data, error, refresh } = useQuery<Comparison>(base + '/' + encodeURIComponent(id), active);
  if (!data) return <p>{error || '读取横评中…'} {error && <button onClick={refresh}>重试查询</button>}</p>;
  const slots = data.report?.slots ?? [];
  const scored = slots.filter(s => s.score !== null);
  const selected = slots.find(s => s.ordinal === Number(query.get('slot'))) ?? slots[0];
  const held = slots.reduce((sum, s) => sum + s.held_micro_cny, 0);
  const diffs = data.report?.differences.filter(d => d !== 'synthetic').map(d => labels[d] ?? d);
  return <>
    <div className="mast between"><div><h1>横评结果 · regex-log</h1>
      <p className="muted">横评编号 <code>{id}</code></p></div>
      <Link className="action" to="/comparisons">新建横评 <ArrowRight /></Link>
    </div>
    {error && <p role="alert">{error} <button onClick={refresh}>刷新</button></p>}
    <div className="panel pad between compare-summary">
      <div><strong>{statuses[data.status]}</strong><p>计划 {data.plan.agents.length} 场 · 已请求 {slots.filter(s => s.calls).length} 场</p></div>
      <div><strong>{data.report?.pass_rate == null ? '暂无有效评分' : Math.round(data.report.pass_rate * 100) + '%'}</strong>
        <p>通过 {scored.filter(s => s.score).length} / 有效 {scored.length} · 未评分 {slots.length - scored.length}</p></div>
      <div><strong>实付 ¥0</strong><p>{data.report ? '模拟结算 ' + fmt(slots.reduce((n,s) => n + s.spent_micro_cny, 0)) +
        ' · 待核对 ' + fmt(held) + ' 微元' : '预算 ' + fmt(data.plan.budget_micro_cny) + ' 微元'}</p></div>
    </div>
    <div className="notice">固定响应仅验证接入，无法用于产品排名。{diffs?.length ? '差异或缺项包括 ' + diffs.join('、') + '。' : ''}</div>
    {!selected ? <section className="panel pad">{active(data) ? '等待独立运行和判分，页面会自动更新。' :
      '缺少可信报告，请核对本地记录。系统不会自动重跑。'}</section> :
      <div className="grid compare results-grid">
        <section className="panel pad">
          <h2>逐场结果</h2>
          <div className="metric-row muted"><span>Agent</span><span>得分</span><span>耗时</span><span>请求</span><span>模拟微元</span></div>
          {slots.map(s => <button key={s.id} className="metric-row" aria-pressed={s === selected}
            onClick={() => change({ slot: String(s.ordinal) })}>
            <span><b>{names[s.id]}</b><small>{statuses[s.state]}</small></span>
            <strong className={s.score == null ? 'warn' : s.score ? 'good' : 'bad'}>{s.score == null ? '未评分' : s.score + ' 分'}</strong>
            <span>{(s.elapsed_ms/1000).toFixed(2)}s</span><span>{s.calls}</span><span>{fmt(s.spent_micro_cny)}</span>
          </button>)}
          <p className="muted">点击场次查看证据 · 仅按有效评分计算通过率</p>
        </section>
        <Evidence key={selected.ordinal} id={id} slot={selected} />
      </div>}
  </>;
}
