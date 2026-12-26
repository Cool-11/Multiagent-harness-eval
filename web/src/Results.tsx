import { useState } from 'react';
import { Check, Link2, ListChecks, RefreshCw, Wallet } from 'lucide-react';
import { Detail, Score } from './Detail';
import { useSearchParams } from 'react-router-dom';
import { active, endpoint, fmt, numberLabel, useQuery, type Experiment } from './api';

const statuses = {
  queued: '排队中', running: '执行中', completed: '已完成', partial: '部分完成', needs_review: '待核对',
};
const states = {
  scored: '已评分', queued: '排队中', blocked: '已拦截', paused: '已暂停', needs_review: '待核对',
  unknown: '待核对', verification_error: '评分异常', preflight_error: '预检失败',
};
const reasons: Record<string, string> = {
  budget: '预算不足', call_limit: '次数用尽', TimeoutError: '调用超时',
  unverified_report: '报告未确认', ValueError: '数据校验异常',
};

function Budget({ data }: { data: Experiment }) {
  const { budget_micro_cny: budget, spent_micro_cny: spent, held_micro_cny: held } = data;
  const used = spent === null || held === null ? null : spent + held;
  const unknown = active(data) ? '等待报告' : '待核对';
  const amounts = [spent, held, used === null ? null : budget - used];
  return <section className="panel pad money">
    <div className="between"><h2 className="line"><Wallet />模拟预算</h2>
      <span className="muted">实际支付　<b className="good">¥{(data.paid_micro_cny / 1e6).toFixed(2)}</b></span>
    </div>
    <div className="amount">{used === null ? unknown : fmt(used)} <small>/ {fmt(budget)} 微元已占用</small></div>
    <div className="meter" aria-hidden="true">
      {used !== null && budget > 0 && amounts.slice(0, 2).map((n, i) =>
        <i key={i} style={{ width: (n! / budget * 100) + '%' }} />)}
    </div>
    <div className="legend">{['已结算', '预留中', '可用'].map((label, i) =>
      <div key={label}><small>{label}</small><b>{amounts[i] === null ? unknown : fmt(amounts[i])}</b></div>)}</div>
  </section>;
}

function Summary({ data }: { data: Experiment }) {
  const [params, setParams] = useSearchParams();
  const { slots, calls } = data;
  const selected = params.get('slot');
  const slot = selected === null ? slots[0] : slots.find(s => String(s.ordinal) === selected);
  const select = (ordinal: number) => setParams({ slot: String(ordinal) });
  const graded = slots.filter(s => s.score !== null);
  const passed = graded.filter(s => s.score === 1).length;
  return <div className="grid results">
    <div className="stack">
      <section className="panel">
        <div className="between pad"><h2 className="line"><ListChecks />场次结果</h2>
          <small>共 {slots.length} 场 · 已评分 {graded.length} 场</small></div>
        <div className="cols labels muted"><span>序号</span><span>用例</span><span>状态</span><span>评分</span><span>结算</span></div>
        {slots.map(s => <button key={s.ordinal} className="cols" aria-pressed={s === slot} onClick={() => select(s.ordinal)}>
          <span className={s === slot ? 'indigo' : 'muted'}>{numberLabel(s.ordinal)}</span>
          <code>{s.case}</code>
          <span className={s.state === 'scored' || active(data) ? '' : 'warn'}>
            {active(data) ? '等待报告' : states[s.state]}
            {s.reason && <small>{reasons[s.reason] ?? s.reason}</small>}
          </span>
          <Score value={s.score} /><span>{s.spent_micro_cny === null ? '—' : fmt(s.spent_micro_cny)}</span>
        </button>)}
        <div className="between foot muted"><span>调用 {calls ?? (active(data) ? '待确认' : '待核对')}{calls !== null && ' 次'}
          {graded.length > 0 && '　·　' + passed + ' 场通过，' + (graded.length - passed) + ' 场未通过'}</span>
          <span>单位 · 微元</span></div>
      </section>
      <Budget data={data} />
    </div>
    {slot ? <Detail id={data.id} slot={slot} count={slots.length} select={select} waiting={active(data)} />
      : <div className="panel pad">无此场次。<button onClick={() => select(1)}>查看第一场</button></div>}
  </div>;
}

export function Results({ id }: { id: string }) {
  const { data, error, refresh } = useQuery(endpoint + '/' + encodeURIComponent(id), active);
  const [copy, setCopy] = useState('');
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(location.href);
      setCopy('已复制');
    } catch {
      setCopy('请复制地址栏链接');
    }
    window.setTimeout(() => setCopy(''), 2000);
  }
  return <>
    <div className="between mast">
      <div>
        <div className="line"><h1>实验结果</h1>
          {data && <span role="status" className={'pill ' + (active(data) ? 'indigo' : data.status === 'completed' ? 'good' : 'warn')}>
            {statuses[data.status]}</span>}
        </div>
        <p className="muted line wrap"><code>{id}</code> / regex-log</p>
      </div>
      <div className="line wrap">
        <button onClick={refresh}><RefreshCw />{error ? '重试查询' : '刷新'}</button>
        <button onClick={copyLink}>{copy === '已复制' ? <Check /> : <Link2 />}{copy || '复制链接'}</button>
      </div>
    </div>
    {error && <div className="notice" role="alert">{error}</div>}
    {data ? <Summary data={data} /> : !error && <p role="status">正在查询实验…</p>}
  </>;
}
