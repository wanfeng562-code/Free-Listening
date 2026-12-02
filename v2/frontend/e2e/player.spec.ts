import { test, expect } from '@playwright/test';
import path from 'node:path';

const screenshots = path.resolve(import.meta.dirname, '../../.runtime/screenshots');

test.beforeEach(async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('密码', { exact: true }).fill('e2e-password');
  await page.getByRole('button', { name: '进入播放器' }).click();
  await expect(page.getByText('好音乐，')).toBeVisible();
});

test('real API collection, playlist, lyrics and playback workflow', async ({ page }) => {
  await page.getByRole('button', { name: '新建歌单', exact: true }).click();
  const create = page.getByRole('dialog', { name: '新建歌单' });
  await create.getByLabel('歌单名称').fill('晚间原声');
  await create.getByRole('button', { name: '创建歌单', exact: true }).click();
  await expect(page.getByRole('button', { name: '晚间原声', exact: true })).toBeVisible();
  await page.getByRole('textbox', { name: '搜索音乐或 B 站链接' }).fill('原声');
  await page.getByRole('textbox', { name: '搜索音乐或 B 站链接' }).press('Enter');
  await expect(page.getByRole('heading', { name: '夜色中的原声' })).toBeVisible();
  await page.getByRole('button', { name: '收藏', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('已收藏');
  await page.getByRole('button', { name: '更多操作', exact: true }).click();
  const editor = page.getByRole('dialog', { name: '作品信息' });
  await editor.getByLabel('LRC 歌词').fill('[00:00.00]测试歌词\n[00:01.00]下一句');
  await editor.getByLabel('选择歌单').selectOption({ label: '晚间原声' });
  await editor.getByRole('button', { name: '加入', exact: true }).click();
  await editor.getByRole('button', { name: '保存信息' }).click();
  await page.getByRole('button', { name: '晚间原声', exact: true }).click();
  await expect(page.getByRole('heading', { name: '晚间原声' })).toBeVisible();
  page.once('dialog', dialog => { void dialog.accept('晚间原声 · 已整理'); });
  await page.getByRole('button', { name: '重命名', exact: true }).click();
  await expect(page.getByRole('heading', { name: '晚间原声 · 已整理' })).toBeVisible();
  const exported = page.waitForEvent('download');
  await page.getByRole('button', { name: '导出歌单', exact: true }).click();
  expect((await exported).suggestedFilename()).toBe('晚间原声 · 已整理.json');
  await page.getByRole('button', { name: '播放全部', exact: true }).click();
  await expect(page.getByRole('button', { name: '暂停', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '打开播放队列', exact: true }).click();
  await expect(page.getByRole('complementary', { name: '播放队列' })).toContainText('夜色中的原声');
  await page.getByRole('button', { name: '关闭队列' }).click();
  await page.screenshot({ path: path.join(screenshots, 'playlist-desktop.png'), fullPage: true });
  await expect(page.getByRole('button', { name: '本地媒体', exact: true })).toHaveCount(0);
  await page.reload();
  await expect(page.locator('.player-info')).toContainText('夜色中的原声');
  await expect(page.locator('.main-play')).toHaveAttribute('aria-label', '播放');
  await page.getByRole('button', { name: '打开播放队列', exact: true }).click();
  await expect(page.getByRole('complementary', { name: '播放队列' })).toContainText('夜色中的原声');
  await page.getByRole('button', { name: '关闭队列' }).click();
  await page.locator('.main-play').click();
  await expect(page.locator('.main-play')).toHaveAttribute('aria-label', '暂停');
  await page.locator('.player-info').click();
  await expect(page.locator('.lyrics-scroll')).toContainText('测试歌词');
  await page.getByRole('button', { name: '晚间原声 · 已整理', exact: true }).click();
  await page.getByRole('button', { name: '夜色中的原声 更多操作', exact: true }).click();
  await page.getByRole('button', { name: '从当前歌单移除', exact: true }).click();
  await expect(page.getByText('这份歌单，等你来填满')).toBeVisible();
  await page.getByRole('button', { name: /^我的收藏/ }).click();
  await expect(page.getByText('夜色中的原声', { exact: true }).first()).toBeVisible();
});

test('mobile layout stays within viewport and private settings do not reveal secrets', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator('.welcome')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: path.join(screenshots, 'home-mobile.png'), fullPage: true });
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByRole('heading', { name: '设置', exact: true })).toBeVisible();
  await expect(page.getByLabel('导入 Netscape Cookie')).toHaveValue('');
  await expect(page.getByLabel('新令牌', { exact: true })).toHaveCount(0);
});

test('pausing during resolution ignores the late playback result', async ({ page }) => {
  let release!: () => void;
  let arrived!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const requested = new Promise<void>(resolve => { arrived = resolve; });
  await page.route('**/api/v1/playback-sessions', async route => { arrived(); await gate; await route.continue(); });
  const search = page.getByRole('textbox', { name: '搜索音乐或 B 站链接' });
  await search.fill('暂停测试'); await search.press('Enter');
  await page.getByRole('button', { name: '播放 夜色中的原声', exact: true }).click();
  await requested;
  await expect(page.locator('.main-play')).toHaveAttribute('aria-label', '暂停');
  await page.locator('.main-play').click();
  const response = page.waitForResponse('**/api/v1/playback-sessions'); release(); await response;
  // Allow media events after the delayed response; an obsolete result must never start audio.
  await page.waitForTimeout(300);
  await expect(page.locator('.main-play')).toHaveAttribute('aria-label', '播放');
});
