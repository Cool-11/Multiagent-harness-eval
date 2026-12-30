import { Check, X, ShieldCheck } from 'lucide-react';
import type { components } from '../../api/client';
import { fmt, useQuery } from './api';

const names = {codex:'Codex', dsh:'DeepSeek Harness', pi:'Pi', opencode:'OpenCode', claude:'Claude Code'};
const probes = ['IP 在前','日期在前','取末日期','IP 超界','前导零','4 月 31 日','2 月 29 日','日期边界','IP 边界','跨行隔离'];
const money = (n: number) => '¥' + (n/1e8).toFixed(6);

export function Live() {
  const {data,error,refresh} = useQuery<components['schemas']['LiveResults']>('/api/v1/live');
  if (!data) return <div className="panel pad">{error ? <>未找到已核验的本机实测报告。 <button onClick={refresh}>刷新</button></> : '加载实测报告…'}</div>;
  const rows = data.rows;
  const total = rows.reduce((n,r) => n + r.cost_fen_millionths, 0);
  const time = new Date(data.started * 1000).toLocaleString('zh-CN',{ timeZone:'Asia/Shanghai' });
  return <div className="stack live">
    <div className="between"><div>
      <h1>真实模型横评 · regex-log</h1>
      <p className="muted">{data.version} · 北京时间 {time} · 每款 1 场</p>
    </div><span className="line good"><ShieldCheck /> 已核验交付与评分证据</span></div>
    <div className="panel pad compare-summary between">
      <div><small>原生测试通过</small><div><strong>{rows.filter(r=>r.score===1).length} / {rows.length}</strong></div></div>
      <div><small>已交付文件</small><div><strong>{rows.length} 份</strong></div></div>
      <div><small>模型请求</small><div><strong>{rows.reduce((n,r)=>n+r.calls,0)} 次</strong></div></div>
      <div><small>按用量估算 · 预算 ¥2.50</small><div><strong>{money(total)}</strong></div></div>
    </div>
    <section className="panel pad">
      <h2>独立评分与用量</h2>
      <div className="table-scroll"><table>
        <thead><tr>{['Agent','原生得分','执行耗时','输入 Token','其中缓存命中','输出 Token','费用估算'].map(label=><th key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map(r=><tr key={r.id}>
          <th>{names[r.id]} <small>{r.version}</small></th>
          <td className={r.score?'good':'bad'}><b>{r.score} 分</b></td>
          <td>{(r.elapsed_ms/1000).toFixed(2)} s</td><td>{fmt(r.inputs)}</td><td>{fmt(r.cached)}</td>
          <td>{fmt(r.outputs)}</td><td>{money(r.cost_fen_millionths)}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="muted">每款上限 ¥0.50。耗时含容器启动和工具执行，不含判分。费用按请求时段及缓存用量估算，最终以平台账单为准。</p>
    </section>
    <section className="panel pad">
      <div className="between"><h2>错误定位 · 10 条补充样例</h2>
        <small className="line"><Check className="good" /> 符合预期 <X className="bad" /> 不符</small></div>
      <div className="table-scroll"><table className="matrix">
        <thead><tr><th>Agent</th>{probes.map(p=><th key={p}>{p}</th>)}</tr></thead>
        <tbody>{rows.map(r=><tr key={r.id}><th>{names[r.id]}</th>
          {probes.map((p,i)=><td key={p}>{r.diagnostics == null ? '—' : r.diagnostics[i] ?
            <Check aria-label="符合预期" className="good" /> : <X aria-label="不符" className="bad" />}</td>)}
        </tr>)}</tbody>
      </table></div>
      <p className="muted">每条样例检查完整提取结果。补充样例仅用于定位错误，不计入原生得分。</p>
    </section>
    <section className="panel pad">
      <h2>评测条件</h2>
      <p>保留各 CLI 的系统提示，经统一适配器使用 DeepSeek Chat Completions。关闭思考模式，温度 0，每款最多两次请求、一次文件写入。没有开放自主测试与迭代修正。各产品系统提示和工具实现不同，单题单轮结果仅供观察。</p>
      <details><summary>查看文件 SHA-256</summary>
        {rows.map(r=><p key={r.id}>{names[r.id]} <code>{r.artifact_sha256}</code></p>)}
      </details>
    </section>
  </div>;
}
