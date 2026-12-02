import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

const seededIds: string[] = [];
test.afterEach(async ({ page }) => {
  for (const id of seededIds.splice(0)) await page.request.delete(`/api/v1/media/${id}`);
});

test('home and filtered favorites play every matching track without loading more rows', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('密码', { exact: true }).fill('e2e-password');
  await page.getByRole('button', { name: '进入播放器' }).click();
  await expect(page.locator('.welcome')).toBeVisible();

  const album = '跨页收藏验收';
  const tracks = Array.from({ length: 106 }, (_, index) => ({
    id: randomUUID(), title: `曲目 ${String(index).padStart(3, '0')}`, album,
    kind: 'video', favorite: true, duration_ms: 30000,
    sources: [{ id: randomUUID(), kind: 'bilibili', page_url: 'https://www.bilibili.com/video/BV1234567890' }],
  }));
  const extra = [
    { ...tracks[0], id: randomUUID(), title: '仅本地', sources: [{ id: randomUUID(), kind: 'local' }] },
    { ...tracks[0], id: randomUUID(), title: '未收藏', favorite: false },
    { ...tracks[0], id: randomUUID(), title: '其他专辑', album: '其他' },
  ];
  const imported = await page.request.post('/api/v1/data/import', {
    data: { version: 2, media: [...tracks, ...extra], playlist: [], play: [] },
  });
  await expect(imported).toBeOK();
  seededIds.push(...[...tracks, ...extra].map(item => item.id));
  await page.reload();
  const home = await page.request.get('/api/v1/media?favorite=true&source=bilibili&limit=500');
  const homeIds = (await home.json()).items.map((item: { id: string }) => item.id);
  await page.getByRole('button', { name: '播放我的收藏' }).click();
  const queued = () => page.evaluate(() => JSON.parse(localStorage.getItem('freelisten.queue') || '{}').queue?.items.map((item: { media: { id: string } }) => item.media.id));
  await expect.poll(queued).toEqual(homeIds);

  await page.getByRole('button', { name: /^我的收藏/ }).click();
  await page.getByLabel('筛选收藏').fill(album);
  // All 106 match on album, but only the first page is visible.
  await expect(page.locator('.page-title')).toContainText('106 个作品');
  await expect(page.locator('.track-row')).toHaveCount(100);
  await page.getByRole('button', { name: '播放全部' }).click();
  // A bulk import may give several rows the same timestamp. The media list and
  // queue both sort ties by UUID, so compare with the complete ordered list.
  const filtered = await page.request.get('/api/v1/media', { params: { q: album, favorite: true, source: 'bilibili', limit: 500 } });
  await expect(filtered).toBeOK();
  const expected: { id: string; title: string }[] = (await filtered.json()).items;
  expect(new Set(expected.map(item => item.id))).toEqual(new Set(tracks.map(item => item.id)));
  await expect.poll(queued).toEqual(expected.map(item => item.id));
  await page.getByRole('button', { name: '打开播放队列', exact: true }).click();
  const last = page.locator('.queue-item').last();
  await expect(last).toContainText(expected.at(-1)!.title);
  const session = page.waitForResponse('**/api/v1/playback-sessions');
  await last.click();
  expect((await session).ok()).toBeTruthy();
  await expect(page.locator('.player-info')).toContainText(expected.at(-1)!.title);
  await expect(page.locator('.main-play')).toHaveAttribute('aria-label', '暂停');
});
