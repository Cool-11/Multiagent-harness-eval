import {
  AlertTriangle, Check, ChevronLeft, ChevronRight, CircleCheck, CircleX, FilePenLine,
  Flag, GitCommitHorizontal, MessagesSquare, Minus, Play, Terminal, X,
} from 'lucide-react';
import { endpoint, fmt, numberLabel, useQuery, type Slot, type Timeline } from './api';

type Available = Extract<Timeline, { availability: 'available' }>;
type Event = Available['events'][number];

export function Score({ value }: { value: Slot['score'] }) {
  if (value === null) return <span className="muted">未评分</span>;
  return <span className={'line score ' + (value ? 'good' : 'bad')}>
    {value ? <CircleCheck /> : <CircleX />}{value} 分
  </span>;
}

function toolSummary(trace: Available) {
  const ends = trace.events.filter(e => e.kind === 'tool.end');
  if (ends.some(e => e.status === 'failed')) return <span className="bad line"><CircleX />失败</span>;
  if (!ends.length || trace.diagnostics.length || ends.some(e => e.status !== 'success' || !e.start_line)) {
    return '未知';
  }
  return <span className="good line"><CircleCheck />成功</span>;
}

function describe(e: Event) {
  if (e.kind === 'tool.start') return e.tool === 'file_change' ? '文件修改' : '工具开始';
  if (e.kind === 'tool.end') {
    const label = e.tool === 'file_change' ? '修改' : '工具';
    return label + (e.status === 'success' ? '成功' : e.status === 'failed' ? '失败' : '结果未知');
  }
  return {
    'thread.started': '会话开始', 'turn.started': '轮次开始', 'turn.completed': '轮次结束',
    'turn.failed': '轮次失败', 'tool.update': '工具更新', error: '异常',
    agent_message: '助手消息', reasoning: '推理事件', todo_list: '任务列表',
  }[e.kind];
}

function EventRow({ event: e }: { event: Event }) {
  const Icon = e.status === 'failed' ? X : e.status === 'success' ? Check :
    e.kind === 'thread.started' ? MessagesSquare : e.kind === 'turn.started' ? Play :
    e.kind === 'turn.completed' ? Flag : e.tool === 'file_change' ? FilePenLine : Terminal;
  const tone = e.status === 'failed' ? 'bad' : e.status === 'success' ? 'good' : e.call_id ? 'indigo' : 'muted';
  return <li>
    <span className={'node ' + tone}><Icon /></span>
    <span className="line wrap">{describe(e)}
      <code>{e.call_id ? [e.tool, e.call_id].filter(Boolean).join(' · ') : e.kind}</code>
      {e.duration_ms !== null && <small>{e.duration_ms} ms</small>}
    </span>
    <small className="mono">{e.start_line && 'L' + e.start_line + ' → '}L{e.source_line}</small>
  </li>;
}

function Evidence({ slot, trace, message, retry }: {
  slot: Slot; trace?: Available; message?: string; retry?: () => void;
}) {
  return <>
    <div className="measures">
      <div><small>独立评分</small><div><Score value={slot.score} /></div></div>
      <div><small>工具执行</small><div>{trace ? toolSummary(trace) :
        ['blocked', 'paused', 'preflight_error'].includes(slot.state) ? '未执行' : '未知'}</div></div>
      <div><small>结算 · 微元</small><div>{slot.spent_micro_cny === null ? '—' : fmt(slot.spent_micro_cny)}</div></div>
    </div>
    <div className="review">
      <div className="between">
        <h3 className="line"><GitCommitHorizontal />执行轨迹</h3>
        <small>{trace ? trace.events.length + ' 个事件 · 源行' : '暂无事件'}</small>
      </div>
      {trace ? <>
        <ol className="timeline">{trace.events.map(event => <EventRow key={event.seq} event={event} />)}</ol>
        {trace.diagnostics.length > 0 && <div className="notice">
          <h3>时间线诊断</h3>
          {trace.diagnostics.map((d, i) => <p key={i}>L{d.source_line} · {d.code}</p>)}
        </div>}
      </> : <div className="empty">
        {retry ? <AlertTriangle /> : <Minus />}
        <p>{message}</p>
        {retry && <button onClick={retry}>重试轨迹查询</button>}
      </div>}
    </div>
  </>;
}

function Trace({ id, slot }: { id: string; slot: Slot }) {
  const { data, error, refresh } = useQuery<Timeline>(endpoint + '/' + id + '/slots/' + slot.ordinal + '/timeline');
  if (!data) return <Evidence slot={slot} message={error || '正在读取时间线…'} retry={error ? refresh : undefined} />;
  if (data.id !== id || data.ordinal !== slot.ordinal) {
    return <Evidence slot={slot} message="轨迹与场次不匹配" retry={refresh} />;
  }
  if (data.availability === 'unavailable') {
    const reasons = { not_generated: '本场未生成时间线', missing: '时间线文件缺失', invalid: '时间线未通过校验' };
    return <Evidence slot={slot} message={reasons[data.reason]} retry={refresh} />;
  }
  return <Evidence slot={slot} trace={data} />;
}

function emptyMessage(slot: Slot) {
  switch (slot.state) {
    case 'blocked': return slot.reason === 'budget' ? '预算不足，未发起调用' : '达到调用上限，未发起调用';
    case 'paused': return '前一场待核对，本场暂停';
    case 'needs_review': return slot.reason === 'TimeoutError' ? '模拟调用超时，暂无完整时间线' : '用量待核对，暂无完整时间线';
    case 'preflight_error': return '预检失败，未发起调用';
    case 'unknown': return '报告未确认，等待核对';
    default: return '正在等待批次报告';
  }
}

export function Detail({ id, slot, count, select, waiting }: {
  id: string; slot: Slot; count: number; select: (ordinal: number) => void; waiting: boolean;
}) {
  return <section className="panel pad details" aria-label="场次详情" aria-live="polite">
    <div className="between">
      <div className="line"><h2>场次 {numberLabel(slot.ordinal)}</h2><code className="indigo">{slot.case}</code></div>
      <div className="line">
        <button className="square" aria-label="上一场" disabled={slot.ordinal === 1}
          onClick={() => select(slot.ordinal - 1)}><ChevronLeft /></button>
        <button className="square" aria-label="下一场" disabled={slot.ordinal === count}
          onClick={() => select(slot.ordinal + 1)}><ChevronRight /></button>
      </div>
    </div>
    {!waiting && (slot.state === 'scored' || slot.state === 'verification_error')
      ? <Trace key={slot.ordinal} id={id} slot={slot} />
      : <Evidence slot={slot} message={emptyMessage(slot)} />}
  </section>;
}
