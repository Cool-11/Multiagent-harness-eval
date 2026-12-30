import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

test('offline demo navigates all controls with no network or viewport overflow', async ({ page }, info) => {
  const cwd = resolve('..');
  const archive = info.outputPath('demo.zip');
  const target = info.outputPath('demo');
  execFileSync('python', ['-B', '-m', 'offline_bundle', archive], { cwd });
  execFileSync('python', ['-m', 'zipfile', '-e', archive, target], { cwd });
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (!r.url().startsWith('file:')) errors.push(r.url()); });
  await page.context().setOffline(true);
  await page.goto(pathToFileURL(join(target, 'index.html')).href);
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 850 });
    await expect(page.getByRole('button')).toHaveCount(4);
    for (const [index, score] of ['1', '0', '未评分', '未评分'].entries()) {
      await page.getByRole('button').nth(index).click();
      await expect(page.locator('#meta')).toContainText('适配分 ' + score);
      await expect(page.locator('.row')).toHaveCount(7);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
    await expect(page.locator('.row').nth(5)).toContainText('越界请求已拒绝');
  }
  expect(errors).toEqual([]);
});
