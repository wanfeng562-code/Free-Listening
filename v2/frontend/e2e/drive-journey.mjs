// Shared playback check for the disposable Quark fixture and read-only replica preview.
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { access, readFile, readdir, unlink, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { promisify } from 'node:util';
import { expect, chromium } from '@playwright/test';

const execute = promisify(execFile);
let input = '';
for await (const chunk of process.stdin) input += chunk;
const params = JSON.parse(input);
const { origin, sourcePath, sha256, size, token } = params;
assert.ok(['fixture', 'preview'].includes(params.mode));
const fixture = params.mode === 'fixture';
const base = fixture ? path.dirname(sourcePath) : '';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const browser = await chromium.launch({ channel: process.platform === 'win32' ? 'chrome' : undefined });
let step = 'starting browser';
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  page.setDefaultTimeout(12000);
  // This boundary substitutes only the Tauri transport. The React NativePlayer
  // must deliver its signed URL and video mode to player_load after the click.
  let playback;
  await page.exposeFunction('captureNativeLoad', args => { playback = args; });
  await page.addInitScript(({ origin, token }) => {
    let id = 0;
    window.__TAURI_EVENT_PLUGIN_INTERNALS__ = { unregisterListener() {} };
    window.__TAURI_INTERNALS__ = {
      metadata: { currentWindow: { label: 'main' }, currentWebview: { label: 'main' } },
      transformCallback: () => ++id,
      async invoke(command, args) {
        if (command === 'bootstrap') return { url: origin, token };
        if (command === 'plugin:event|listen') return ++id;
        if (command === 'player_load') return window.captureNativeLoad(args);
      },
    };
  }, { origin, token });
  await page.goto(origin);
  const lists = await page.request.get(origin + '/api/v1/playlists', { headers: { Authorization: 'Bearer ' + token } });
  const saved = (await lists.json()).items.find(p => p.id === params.playlist_id);
  const playlist = page.getByRole('button', { name: saved.name, exact: true });
  await playlist.click();
  const row = page.locator('.track-row');
  const more = row.getByRole('button', { name: /更多操作/ });
  const video = row.getByRole('button', { name: /播放视频/ });
  const panel = page.getByRole('group', { name: '网盘归档' });
  const upload = panel.getByRole('button', { name: '上传并校验' });
  const release = panel.getByRole('button', { name: '校验并释放本地原文件' });
  const close = page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true });
  page.on('dialog', d => d.accept());
  const endpoint = '/api/v1/media/' + params.media_id + '/archive';
  const status = async () => (await page.request.get(origin + endpoint, { headers: { Authorization: 'Bearer ' + token } })).json();
  const expectSource = async () => assert.equal(digest(await readFile(sourcePath)), sha256);
  const action = async (button, suffix = '') => {
    const response = page.waitForResponse(r => r.url() === origin + endpoint + suffix && r.request().method() === 'POST');
    await button.click();
    return (await response).status();
  };

  if (fixture) {
    await more.click();
    step = 'refusing release while one account is unauthorized';
    await expect(release).toBeDisabled();
    assert.equal(await action(upload), 409);
    await expect(panel.getByRole('alert')).toBeVisible();
    await expect(release).toBeDisabled();
    assert.equal((await status()).replicas.find(r => r.provider === 'quark').state, 'pending');
    await expectSource();
    await unlink(path.join(base, 'quark', 'offline'));
    assert.equal(await action(upload), 200);
    await expect(release).toBeEnabled();
    const originalReceipt = await status();
    assert.equal(originalReceipt.replicas.length, 1);
    for (const item of originalReceipt.replicas) {
      assert.equal(item.sha256, sha256);
      assert.equal(item.bytes, size);
    }
    step = 'refusing release after post-archive remote corruption';
    const [object] = await readdir(path.join(base, 'quark'));
    const corrupt = Buffer.from(await readFile(sourcePath));
    corrupt[corrupt.length - 1] ^= 1;
    await writeFile(path.join(base, 'quark', object), corrupt);
    assert.equal(await action(release, '/release'), 409);
    await expect(panel.getByRole('alert')).toBeVisible();
    await expect(release).toBeDisabled();
    await expectSource();
    step = 'repairing the replica and releasing the local original';
    assert.equal(await action(upload), 200);
    await expect(release).toBeEnabled();
    assert.equal(await action(release, '/release'), 200);
    await expect(panel.getByText(/本地原文件已释放/)).toBeVisible();
    await assert.rejects(access(sourcePath), { code: 'ENOENT' });
    assert.equal((await status()).cached, false);

    await close.click();
  }
  step = 'playing the video from its original playlist row';
  const sessionResponse = page.waitForResponse(r => r.url() === origin + '/api/v1/playback-sessions'
    && r.request().method() === 'POST', { timeout: fixture ? 15000 : 180000 });
  await video.click();
  const session = await sessionResponse;
  assert.equal(session.request().postDataJSON().media_id, params.media_id);
  if (!session.ok()) {
    const error = await session.json();
    throw new Error('Playback session failed: ' + session.status() + ' ' + error.code);
  }
  await expect.poll(() => playback?.mode).toBe('video');
  const url = new URL(playback.source.streams[0].url);
  assert.equal(url.origin, origin);
  assert.equal(playback.source.streams[0].kind, 'video');
  assert.ok(url.pathname.startsWith('/api/v1/streams/'));
  assert.equal((await status()).cached, true);
  const ranged = await page.request.get(url.href, { headers: { Range: 'bytes=101-228' } });
  assert.equal(ranged.status(), 206);
  assert.equal(ranged.headers()['content-range'], 'bytes 101-228/' + size);
  const full = await (await page.request.get(url.href)).body();
  assert.equal(digest(full), sha256);
  assert.ok((await ranged.body()).equals(full.subarray(101, 229)));
  const opts = { timeout: 25000, windowsHide: true };
  const probe = await execute(params.ffprobe || 'ffprobe', ['-v', 'error', '-show_entries', 'stream=codec_type,codec_name,width,height',
    '-of', 'json', url.href], opts);
  const streams = JSON.parse(probe.stdout).streams;
  assert.ok(streams.some(s => s.codec_type === 'video' && s.codec_name === 'h264' && s.width === 320 && s.height === 180));
  assert.ok(streams.some(s => s.codec_type === 'audio' && s.codec_name === 'aac'));
  step = 'decoding the signed stream with mpv';
  const mpv = await execute(params.mpv, ['--no-config', '--ao=null', '--vo=null', '--terminal=yes', '--ytdl=no',
    '--frames=36', '--msg-level=all=warn,cplayer=info', url.href], opts);
  const log = mpv.stdout + mpv.stderr;
  assert.ok(/AO:\s*\[null\]/.test(log), 'mpv did not open its audio output');
  assert.ok(/VO:\s*\[null\]\s*320x180/.test(log), 'mpv did not open its 320x180 video output');
  if (fixture) {
    step = 'evicting the verified playback cache';
    await playlist.click();
    await more.click();
    const evict = panel.getByRole('button', { name: '清除本机播放缓存' });
    assert.equal(await action(evict, '/evict'), 200);
    await expect(evict).toHaveCount(0);
    assert.deepEqual(await readdir(path.join(base, 'profile', 'drive-archive', 'cache')), []);
  }
  const tracks = await (await page.request.get(origin + '/api/v1/playlists/' + params.playlist_id + '/tracks',
    { headers: { Authorization: 'Bearer ' + token } })).json();
  assert.deepEqual(tracks.playlist.entry_ids, params.entry_ids);
  assert.deepEqual(tracks.items.map(item => item.id), [params.media_id]);
  console.log(JSON.stringify({ bytes: size, sha256, codecs: streams.map(s => s.codec_name),
    range: ranged.status(), mpvDecoded: true, originalPlaylistEntry: true,
    ...(fixture ? { cachedAfterEvict: (await status()).cached, deniedUnauthorized: true, deniedCorrupt: true } : {}) }));
} catch (error) {
  const msg = String(error.message).replaceAll(token, '[redacted]').replace(/ticket=[^\s"']+/g, 'ticket=[redacted]');
  throw new Error(step + ' — ' + msg);
} finally {
  await browser.close();
}
