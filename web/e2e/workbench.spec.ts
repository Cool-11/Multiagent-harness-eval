import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { mkdtemp, rm } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import example from '../../examples/mock.json' with { type: 'json' };

// Use the built Nest server with its own database schema and report directory.
const api = createRequire(new URL('../../api/package.json', import.meta.url));
const { createApp } = api('./dist/src/app.js');
const { database, migrate } = api('./dist/src/migrate.js');

test('create, inspect, refresh, restart and open by ID without duplicate runs', async ({ page }) => {
  test.setTimeout(60000);
  const schema = 'web_' + randomUUID().replaceAll('-', '');
  const url = new URL(process.env.TEST_DATABASE_URL!);
  const admin = database(url.href);
  url.searchParams.set('options', '-c search_path=' + schema);
  const pool = database(url.href);
  const root = await mkdtemp(join(tmpdir(), 'eval-web-'));
  const start = async () => {
    const app = await createApp(pool, root);
    await app.listen(3015, '127.0.0.1');
    return app;
  };
  let server;
  const errors: string[] = [];
  const bodies: Promise<string>[] = [];
  const posts: unknown[] = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', req => { if (req.method() === 'POST') posts.push(req.postDataJSON()); });
  page.on('response', response => {
    if (response.url().includes('/api/')) bodies.push(response.text());
  });
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const details = page.getByRole('region', { name: '场次详情' });
  const capture = async (name: string) => {
    if (process.env.E2E_SCREENSHOTS) {
      await page.screenshot({ path: join(process.env.E2E_SCREENSHOTS, name + '.png'), fullPage: true });
    }
  };
  const fits = async () => expect(await page.evaluate(() =>
    document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  try {
    await admin.query('CREATE SCHEMA ' + schema);
    await migrate(pool);
    server = await start();
    await page.goto('/');
    await fits();
    await capture('create');
    await click('创建实验');
    await expect(page.getByText('已完成', { exact: true })).toBeVisible();
    expect(posts).toEqual([example]);
    const wrong = page.getByRole('button', { name: /002.*wrong/ });
    await wrong.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/slot=2/);
    await expect(wrong).toHaveAttribute('aria-pressed', 'true');
    await expect(details.getByText('场次 002')).toBeVisible();
    await expect(details.getByText('修改成功')).toBeVisible();
    await expect(details.getByText('0 分', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: /001.*retry.*1 分/ })).toBeVisible();
    await expect(page.getByText('已结算', { exact: true }).locator('..')).toContainText('4,000');
    await expect(page.getByText('¥0.00')).toBeVisible();
    await capture('result');
    const id = new URL(page.url()).pathname.split('/').pop()!;
    await fits();
    await server.close();
    server = await start();
    await page.reload();
    await expect(page.getByText('修改成功')).toBeVisible();
    await expect(wrong).toHaveAttribute('aria-pressed', 'true');
    await expect(details.getByText('0 分', { exact: true })).toBeVisible();
    await page.setViewportSize({ width: 360, height: 800 });
    await fits();
    await capture('narrow');
    await page.goto('/');
    await fits();
    await capture('narrow-create');
    await page.setViewportSize({ width: 320, height: 740 });
    await fits();
    await page.getByLabel('实验 ID').fill(id);
    await click('打开实验');
    await expect(page.getByText('已完成', { exact: true })).toBeVisible();
    await expect(details.getByText('修改成功')).toBeVisible();
    await fits();
    await page.goto('/');
    await click('预算拦截');
    await click('创建实验');
    await expect(page.getByText('部分完成', { exact: true })).toBeVisible();
    await expect(page.getByText(/预算不足/).first()).toBeVisible();
    await capture('blocked');
    await fits();
    await page.goto('/');
    await click('超时暂停');
    await click('创建实验');
    await expect(page.getByText('已暂停', { exact: true })).toBeVisible();
    await expect(page.getByText('未评分').first()).toBeVisible();
    await capture('timeout');
    await expect(page.getByText('预留中').locator('..')).toContainText('4,000');
    await fits();
    await page.goto('/experiments/' + randomUUID());
    await expect(page.getByText(/核对实验编号/)).toBeVisible();
    expect(posts).toHaveLength(3);
    const counts = await pool.query('SELECT count(*)::int AS n FROM experiments');
    expect(counts.rows[0].n).toBe(3);
    const slots = await pool.query('SELECT count(*)::int AS n FROM experiment_slots');
    expect(slots.rows[0].n).toBe(6);
    expect((await Promise.all(bodies)).join('') + await page.locator('body').innerText())
      .not.toMatch(/events\.jsonl|timeline\.json|[a-z]:\\\\|\/tmp\/|source_sha256|artifact_sha256/i);
    expect(errors).toEqual([]);
  } finally {
    await server?.close();
    await pool.end();
    await admin.query('DROP SCHEMA IF EXISTS ' + schema + ' CASCADE');
    await admin.end();
    await rm(root, { recursive: true, force: true });
  }
});

test('comparison creation, budget block and reopening by ID', async ({ page }) => {
  const schema = 'cmp_' + randomUUID().replaceAll('-', '');
  const url = new URL(process.env.TEST_DATABASE_URL!);
  const admin = database(url.href);
  url.searchParams.set('options', '-c search_path=' + schema);
  const pool = database(url.href);
  const root = await mkdtemp(join(tmpdir(), 'eval-comparison-'));
  let server;
  try {
    await admin.query('CREATE SCHEMA ' + schema);
    await migrate(pool);
    server = await createApp(pool, root);
    await server.listen(3015, '127.0.0.1');
    // CI has no agent image. Test availability UX, then exercise the real zero-budget API.
    await page.route('**/api/v1/comparisons/options', async route => {
      const response = await route.fetch();
      await route.fulfill({ json: { ...await response.json(), available: true } });
    });
    await page.goto('/');
    await page.getByRole('link', { name: '多 Agent 横评' }).click();
    await page.getByRole('button', { name: '全选' }).click();
    await expect(page.getByText('5 场 · 每款 1 轮')).toBeVisible();
    await page.getByLabel('批次模拟预算（微元）').fill('0');
    await page.getByRole('button', { name: '创建横评' }).click();
    await expect(page.getByText('部分完成')).toBeVisible();
    await expect(page.getByText('暂无有效评分')).toBeVisible();
    await expect(page.getByText('未评分', { exact: true })).toHaveCount(5);
    await page.getByRole('button', { name: /Claude Code/ }).click();
    await expect(page.getByText('轨迹不可用')).toBeVisible();
    await page.reload();
    await expect(page.getByText('Claude Code · 交付证据')).toBeVisible();
    const id = new URL(page.url()).pathname.split('/').pop()!;
    await page.getByRole('link', { name: '新建横评' }).click();
    await page.getByLabel('横评编号').fill(id);
    await page.getByRole('button', { name: '打开横评' }).click();
    await expect(page.getByText('部分完成')).toBeVisible();
    await page.setViewportSize({ width: 375, height: 810 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  } finally {
    await server?.close();
    await pool.end();
    await admin.query('DROP SCHEMA IF EXISTS ' + schema + ' CASCADE');
    await admin.end();
    await rm(root, { recursive: true, force: true });
  }
});
