import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowDown, ArrowUp, ListOrdered, Play, Plus, ShieldCheck, SlidersHorizontal, Trash2 } from 'lucide-react';
import { endpoint, numberLabel, type Plan } from './api';

declare const __MOCK_PLAN__: Plan;
const example = __MOCK_PLAN__;
const presets: Record<string, Plan> = {
  标准样例: example,
  超时暂停: { ...example, cases: ['timeout', 'pass'] },
  预算拦截: { ...example, budget_micro_cny: 3999 },
};
const fields = [
  ['budget_micro_cny', '批次预算', '微元', 0],
  ['max_calls', '调用上限', '次', 0],
  ['timeout_ms', '模拟超时', 'ms', 1],
  ['input_limit', '输入上限', 'tokens', 1],
  ['output_limit', '输出上限', 'tokens', 1],
  ['input_price', '输入单价', '元 / 百万 tokens', 1],
  ['output_price', '输出单价', '元 / 百万 tokens', 1],
] as const;
type Case = Plan['cases'][number];
const names: Record<Case, string> = {
  pass: '正确答案', wrong: '错误答案', retry: '预检重试', timeout: '模拟超时',
  missing: '用量缺失', overrun: '用量越界',
};
type Intent = { key: string; plan: Plan };
const storageKey = 'harness.pending.v1';

function restore(): Intent | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null');
    if (typeof saved?.key === 'string' && Array.isArray(saved.plan?.cases)
        && saved.plan.cases.length && saved.plan.cases.every((c: string) => Object.hasOwn(names, c))
        && fields.every(([k, , , min]) => Number.isSafeInteger(saved.plan[k]) && saved.plan[k] >= min)) {
      return saved;
    }
  } catch {
    // An unreadable draft must never trigger an automatic submission.
  }
  return null;
}

function inputs(plan: Plan) {
  return Object.fromEntries(fields.map(([key]) => [key, String(plan[key])]));
}

export function Create() {
  const navigate = useNavigate();
  const [pending, setPending] = useState(restore);
  const [values, setValues] = useState(() => inputs(pending?.plan ?? example));
  const [cases, setCases] = useState(pending?.plan.cases ?? example.cases);
  const [preset, setPreset] = useState(pending ? '' : '标准样例');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const inFlight = useRef<AbortController | null>(null);
  useEffect(() => () => inFlight.current?.abort(), []);

  function edit(next: Plan['cases']) {
    setPreset('');
    setError('');
    setCases(next);
  }
  function move(i: number, step: number) {
    const next = [...cases];
    [next[i], next[i + step]] = [next[i + step], next[i]];
    edit(next);
  }
  function release() {
    sessionStorage.removeItem(storageKey);
    setPending(null);
    setError('');
  }
  async function submit() {
    if (inFlight.current) return;
    let intent = pending;
    if (!intent) {
      const plan: Plan = { ...example, cases };
      for (const [key, label, , min] of fields) {
        const n = Number(values[key]);
        if (!/^\d+$/.test(values[key]) || !Number.isSafeInteger(n) || n < min) {
          setError(label + '必须是' + (min ? '正整数' : '非负整数') + '，且不超过安全整数范围。');
          return;
        }
        plan[key] = n;
      }
      intent = { key: crypto.randomUUID(), plan };
      try {
        sessionStorage.setItem(storageKey, JSON.stringify(intent));
      } catch {
        setError('无法保存请求键，请允许此页面使用会话存储后重试。');
        return;
      }
      setPending(intent);
    }
    const controller = new AbortController();
    inFlight.current = controller;
    setBusy(true);
    setError('');
    try {
      const response = await fetch(endpoint, {
        method: 'POST', signal: controller.signal,
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': intent.key },
        body: JSON.stringify(intent.plan),
      });
      if (controller.signal.aborted) return;
      if (response.status === 400 || response.status === 409) {
        release();
        setError(response.status === 400 ? '计划参数无效，请检查后再提交。' : '请求键冲突，请核对计划后重新创建实验。');
        return;
      }
      if (response.status !== 202) throw Error();
      const { id } = await response.json();
      if (controller.signal.aborted) return;
      if (!id || typeof id !== 'string') throw Error();
      release();
      navigate('/experiments/' + encodeURIComponent(id));
    } catch {
      if (!controller.signal.aborted) setError('提交结果尚未确认。重试会沿用原请求键和计划。');
    } finally {
      inFlight.current = null;
      setBusy(false);
    }
  }

  return <form onSubmit={e => { e.preventDefault(); void submit(); }} noValidate>
    <div className="mast between">
      <div><h1>创建模拟实验</h1>
        <p className="muted">regex-log　/　合成日志　/　本地判分</p></div>
      <div className="presets line" aria-label="预设计划">
        {Object.entries(presets).map(([title, plan]) =>
          <button key={title} type="button" disabled={!!pending} aria-pressed={preset === title}
            onClick={() => { setValues(inputs(plan)); edit(plan.cases); setPreset(title); }}>{title}</button>)}
      </div>
    </div>
    <div className="grid">
      <section className="panel pad settings">
        <h2 className="line"><SlidersHorizontal />计划参数</h2>
        <div className="inputs">
          {fields.map(([key, label, unit]) => <label key={key}>
            <span>{label}</span>
            <span className="field">
              <input aria-label={label} inputMode="numeric" required disabled={!!pending}
                value={values[key]} onChange={e => {
                  setValues({ ...values, [key]: e.target.value });
                  setError('');
                  setPreset('');
                }} />
              <small>{unit}</small>
            </span>
          </label>)}
        </div>
        <p className="muted hint">每场调用前按输入和输出上限预留费用。预算不足时，该场会被拦截。</p>
      </section>
      <section className="panel pad">
        <div className="between"><h2 className="line"><ListOrdered />执行顺序</h2>
          <small>共 {cases.length} 场</small></div>
        <div className="cases">
          {cases.map((key, i) => <div className="line case" key={i}>
            <small>{numberLabel(i + 1)}</small>
            <select aria-label={'用例 ' + (i + 1)} value={key} disabled={!!pending}
              onChange={e => edit(cases.map((v, j) => j === i ? e.target.value as Case : v))}>
              {Object.entries(names).map(([value, name]) =>
                <option key={value} value={value}>{value} · {name}</option>)}
            </select>
            <div className="line controls">
              <button type="button" aria-label={'上移场次 ' + (i + 1)} disabled={!!pending || i === 0}
                onClick={() => move(i, -1)}><ArrowUp /></button>
              <button type="button" aria-label={'下移场次 ' + (i + 1)} disabled={!!pending || i === cases.length - 1}
                onClick={() => move(i, 1)}><ArrowDown /></button>
              <button type="button" aria-label={'移除场次 ' + (i + 1)} disabled={!!pending || cases.length === 1}
                onClick={() => edit(cases.filter((_, j) => j !== i))}><Trash2 /></button>
            </div>
          </div>)}
        </div>
        <button className="add" type="button" disabled={!!pending} onClick={() => edit([...cases, 'pass'])}>
          <Plus />添加场次
        </button>
        <div className="submit">
          <p className="muted line"><ShieldCheck />仅本地模拟，不产生实际费用</p>
          {error && <div role="alert" className="notice">{error}</div>}
          {pending && !busy && <>
            {!error && <div className="notice">存在未确认的提交，可使用原计划重试。</div>}
            <button type="button" onClick={release}>放弃重试并编辑新实验</button>
          </>}
          <button type="submit" disabled={busy} className="primary launch">
            <Play />{busy ? '正在提交…' : pending ? '重试提交' : '创建实验'}
          </button>
        </div>
      </section>
    </div>
  </form>;
}
