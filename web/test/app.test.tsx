import { afterEach, expect, test, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';
import { App } from '../src/App';
import type { components } from '../../api/client';

const id = '91ff5ffe-c0b0-4277-a0ee-822543cbcc34';
const path = '/experiments/' + id;
const result: components['schemas']['Experiment'] = {
  id, status: 'completed', product_run: false, paid_micro_cny: 0,
  calls: 2, spent_micro_cny: 4000, held_micro_cny: 0, budget_micro_cny: 6000,
  slots: [
    { ordinal: 1, case: 'retry', state: 'scored', reason: null, score: 1, spent_micro_cny: 2000 },
    { ordinal: 2, case: 'wrong', state: 'scored', reason: null, score: 0, spent_micro_cny: 2000 },
  ],
};

const request = vi.fn();
const json = (data: unknown, status = 200) => Response.json(data, { status });
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
function openPage(route = '/') {
  vi.stubGlobal('fetch', request);
  history.replaceState(null, '', route);
  return render(<BrowserRouter><App /></BrowserRouter>);
}
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  request.mockReset();
});

test('open by ID, distinguish offline from 404 and retry only the lookup', async () => {
  request.mockRejectedValueOnce(Error()).mockResolvedValueOnce(json({}, 404));
  openPage();
  fireEvent.change(screen.getByLabelText('实验 ID'), { target: { value: id } });
  click('打开实验');
  await screen.findByText(/无法连接/);
  click('重试查询');
  await screen.findByText(/核对实验编号/);
  expect(location.pathname).toBe(path);
  expect(request.mock.calls.map(([url, options]) => [url, options?.method ?? 'GET']))
    .toEqual(Array(2).fill(['/api/v1' + path, 'GET']));
});

test('direct link keeps real zero, shows simulation and preserves reserved amount', async () => {
  request.mockResolvedValueOnce(json(result)).mockResolvedValue(json({
    id, ordinal: 2, availability: 'unavailable', reason: 'missing',
  }));
  openPage(path + '?slot=2');
  await screen.findByText('已完成');
  expect(screen.getAllByText('0 分').length).toBeGreaterThan(0);
  expect(screen.getAllByText('本地模拟').length).toBeGreaterThan(0);
  expect(screen.getByText('¥0.00')).toBeTruthy();
  expect(screen.getByText('已结算').parentElement?.textContent).toContain('4,000');
  expect(request.mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true);
});

test.each([4000, null])('unscored calls with held=%s never become zero scores', async held => {
  request.mockResolvedValueOnce(json({
    ...result, status: 'needs_review', held_micro_cny: held, spent_micro_cny: held === null ? null : 0,
    slots: result.slots.map(s => ({ ...s, state: 'needs_review', score: null, spent_micro_cny: null })),
  }));
  openPage(path);
  await screen.findAllByText('未评分');
  expect(screen.queryByText('0 分')).toBeNull();
  expect(screen.getAllByText(held === null ? '待核对' : '4,000').length).toBeGreaterThan(0);
});

test('poll after response, stop on terminal status and abort on switch and unmount', async () => {
  vi.useFakeTimers();
  const other = 'f96d5a3e-5d3b-4c6e-9529-6c2d13745be1';
  const terminal = { ...result, status: 'partial', slots: result.slots.map(s =>
    ({ ...s, state: 'blocked', reason: 'budget', score: null, spent_micro_cny: null })) };
  request.mockResolvedValueOnce(json({ ...result, status: 'running' }))
    .mockResolvedValueOnce(json(terminal)).mockImplementation(() => new Promise(() => {}));
  const app = openPage(path);
  const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  await tick(0);
  await tick(999);
  expect(request).toHaveBeenCalledTimes(1);
  await tick(1);
  await tick(5000);
  expect(request).toHaveBeenCalledTimes(2);
  click('刷新');
  const old = request.mock.calls.at(-1)![1].signal;
  await act(async () => {
    history.pushState(null, '', '/experiments/' + other);
    window.dispatchEvent(new PopStateEvent('popstate'));
  });
  expect(old.aborted).toBe(true);
  expect(request.mock.calls.at(-1)![0]).toContain(other);
  app.unmount();
  expect(request.mock.calls.at(-1)![1].signal.aborted).toBe(true);
});

test('edit, reorder and repeat cases, disallow empty and invalid plans', async () => {
  openPage();
  const amount = screen.getByLabelText('批次预算');
  fireEvent.change(amount, { target: { value: '-1' } });
  click('创建实验');
  expect(screen.getByRole('alert')).toBeTruthy();
  expect(request).not.toHaveBeenCalled();
  click('标准样例');
  click('添加场次');
  fireEvent.change(screen.getByLabelText('用例 3'), { target: { value: 'wrong' } });
  click('上移场次 2');
  request.mockResolvedValue(json({}, 400));
  click('创建实验');
  await screen.findByRole('alert');
  const plan = JSON.parse(request.mock.calls[0][1].body);
  expect(plan.cases).toEqual(['wrong', 'retry', 'wrong']);
  expect(plan.budget_micro_cny).toBe(6000);
  click('移除场次 3');
  click('移除场次 2');
  expect((screen.getByRole('button', { name: '移除场次 1' }) as HTMLButtonElement).disabled).toBe(true);
});

test('a lost response survives refresh without auto-post and retries exactly the same request', async () => {
  let fail!: () => void;
  request.mockImplementationOnce(() => new Promise((_, reject) => { fail = () => reject(Error()); }))
    .mockResolvedValueOnce(json({ id }, 202)).mockResolvedValueOnce(json(result))
    .mockResolvedValue(json({ id, ordinal: 1, availability: 'unavailable', reason: 'missing' }));
  const first = openPage();
  const submit = screen.getByRole('button', { name: '创建实验' });
  fireEvent.click(submit);
  fireEvent.click(submit);
  expect(request).toHaveBeenCalledTimes(1);
  fail();
  await screen.findByText('重试提交');
  first.unmount();
  openPage();
  expect(request).toHaveBeenCalledTimes(1);
  click('重试提交');
  await screen.findByText('已完成');
  expect(request.mock.calls[1][1].headers).toEqual(request.mock.calls[0][1].headers);
  expect(request.mock.calls[1][1].body).toEqual(request.mock.calls[0][1].body);
  expect(request.mock.calls[0][1].headers['Idempotency-Key']).toBeTruthy();
  expect(sessionStorage.length).toBe(0);
});

test.each([400, 409])('HTTP %s keeps plan and never silently resubmits', async status => {
  request.mockResolvedValue(json({}, status));
  openPage();
  click('预算拦截');
  click('创建实验');
  const error = await screen.findByRole('alert');
  expect(error.textContent).toMatch(status === 409 ? /冲突/ : /参数/);
  expect((screen.getByLabelText('批次预算') as HTMLInputElement).value).toBe('3999');
  expect(request).toHaveBeenCalledTimes(1);
});

test('late trace cannot replace selected result and missing trace keeps score and costs', async () => {
  let finish!: (r: Response) => void;
  const event = { seq: 1, source_line: 1, kind: 'turn.completed', status: null,
    tool: null, call_id: null, duration_ms: null, start_line: null };
  request.mockResolvedValueOnce(json(result))
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(json({ id, ordinal: 2, availability: 'available',
      events: [event], diagnostics: [{ code: 'missing_result', source_line: 3 }] }))
    .mockResolvedValueOnce(json({ id, ordinal: 1, availability: 'unavailable', reason: 'missing' }));
  openPage(path);
  await screen.findByText('已完成');
  click('下一场');
  await screen.findByText('轮次结束');
  await act(async () => finish(json({ id, ordinal: 1, availability: 'available',
    events: [event], diagnostics: [] })));
  expect(location.search).toBe('?slot=2');
  expect(screen.getByText(/missing_result/)).toBeTruthy();
  expect(screen.getAllByText('0 分')).toHaveLength(2);
  click('上一场');
  await screen.findByText(/时间线文件缺失/);
  expect(screen.getAllByText('1 分')).toHaveLength(2);
  expect(within(screen.getByRole('region', { name: '场次详情' })).getByText('2,000')).toBeTruthy();
});

test('unavailable evidence and crossed IDs leave the selected score intact', async () => {
  request.mockResolvedValueOnce(json(result)).mockResolvedValueOnce(json({
    id: 'other', ordinal: 2, availability: 'available', events: [], diagnostics: [],
  }));
  openPage(path + '?slot=2');
  await screen.findByText(/轨迹与场次不匹配/);
  expect(screen.getAllByText('0 分')).toHaveLength(2);
});

test('comparison excludes unscored slots and shows unavailable evidence', async () => {
  const slots = [1, 0, null].map((score, i) => ({
    id: ['codex','dsh','pi'][i], ordinal: i + 1, score, version: '1.0.0', protocol: 'messages',
    calls: 2, elapsed_ms: 34, spent_micro_cny: 2000, held_micro_cny: score === null ? 4000 : 0,
    state: score === null ? 'needs_review' : 'scored', settings: [],
  }));
  request.mockResolvedValueOnce(json({ id, status: 'needs_review', plan: { agents: slots, budget_micro_cny: 30000 },
    report: { differences: ['synthetic','system'], slots, pass_rate: 0.5 } }))
    .mockResolvedValue(json({ available: false, events: [] }));
  openPage('/comparisons/' + id);
  await screen.findByText('50%');
  expect(screen.getAllByText('0 分').length).toBeGreaterThan(0);
  expect(screen.getByText('未评分')).toBeTruthy();
  expect(screen.getByText(/待核对 4,000/)).toBeTruthy();
  await screen.findByText('轨迹不可用');
});

test('live results show real zeros and do not trigger paid requests', async () => {
  request.mockResolvedValue(json({ started: 1798546980, version: 'DeepSeek-V4.1-Flash',
    rows: ['codex','dsh','pi','opencode','claude'].map(id => ({id, version:'1.0.0',
      elapsed_ms: 1000, score: 0, inputs: 500, cached: 50, outputs: 300, calls: 2,
      artifact_sha256: '0'.repeat(64), diagnostics:Array(10).fill(false), cost_fen_millionths:165100 })) }));
  openPage('/live');
  await screen.findByText('0 / 5');
  expect(screen.getAllByText('0 分')).toHaveLength(5);
  expect(screen.getByText('¥0.008255')).toBeTruthy();
  expect(request.mock.calls.every(([url, options]) => url === '/api/v1/live' && !options?.method)).toBe(true);
});
