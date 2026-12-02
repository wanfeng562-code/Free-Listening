import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

test('moving and removing the second occurrence respects entry IDs and hidden slots', async ({ page }) => {
  const api = page.request;
  await expect(await api.post('/api/v1/auth/login', { data: { password: 'e2e-password' } })).toBeOK();
  const duplicate = randomUUID();
  const hiddenLocal = randomUUID();
  const other = randomUUID();
  const playlistId = randomUUID();
  const entryIds = Array.from({ length: 4 }, () => randomUUID());
  const name = '含有重复条目的混合歌单';
  const path = `/api/v1/playlists/${playlistId}`;
  const documents = [
    { id: duplicate, title: '重复曲目', sources: [{ kind: 'bilibili' }] },
    { id: hiddenLocal, title: '隐藏的本地作品', sources: [{ kind: 'local' }] },
    { id: other, title: '另一首在线作品', sources: [{ kind: 'bilibili' }] },
  ];
  for (const data of documents) await expect(await api.post('/api/v1/media', { data })).toBeOK();
  await expect(await api.put(path, { data: {
    id: playlistId, name, items: [duplicate, hiddenLocal, other, duplicate], entry_ids: entryIds,
  } })).toBeOK();

  await page.goto('/');
  await page.getByRole('button', { name, exact: true }).click();
  const rows = page.locator('.track-row');
  await expect(rows).toHaveCount(3);
  await page.getByRole('textbox', { name: '筛选收藏' }).fill('重复曲目');
  await expect(rows).toHaveCount(2);
  await rows.nth(1).dragTo(rows.nth(0));
  const readPlaylist = async () => (await (await api.get(path + '/tracks')).json()).playlist;
  await expect.poll(async () => (await readPlaylist()).entry_ids).toEqual(
    [entryIds[3], entryIds[1], entryIds[2], entryIds[0]]
  );
  await expect(rows).toHaveCount(2);
  await rows.nth(1).getByRole('button', { name: '重复曲目 更多操作' }).click();
  await page.getByRole('button', { name: '从当前歌单移除' }).click();
  await expect(rows).toHaveCount(1);
  const saved = await readPlaylist();
  expect(saved.entry_ids).toEqual([entryIds[3], entryIds[1], entryIds[2]]);
  expect(saved.items).toEqual([duplicate, hiddenLocal, other]);
  await page.reload();
  await page.getByRole('button', { name, exact: true }).click();
  await expect(rows.locator('.track-title strong')).toHaveText(['重复曲目', '另一首在线作品']);
});
