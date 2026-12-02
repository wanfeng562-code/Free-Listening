import { useEffect, useState } from 'react';
import { Check, Cloud, KeyRound, Monitor, Palette } from 'lucide-react';
import { api, send } from '../api';
import type { Bootstrap, SyncStatus } from '../types';

import { CloudDrives } from './CloudDrives';
import { BackupSettings } from './BackupSettings';

export interface Preferences { theme: 'system' | 'light' | 'dark'; volume: number; download_dir: string; max_concurrent: number }
export function SettingsView({ bootstrap, notify, applyTheme }: { bootstrap: Bootstrap; notify: (message: string) => void; applyTheme: (theme: string) => void }) {
  const [preferences, setPreferences] = useState<Preferences>({ theme: 'system', volume: 80, download_dir: '', max_concurrent: 3 });
  const [sync, setSync] = useState<SyncStatus | null>(null);
  const [url, setUrl] = useState(''); const [deviceToken, setDeviceToken] = useState('');
  const [cookies, setCookies] = useState(''); const [configured, setConfigured] = useState(false);
  const [newToken, setNewToken] = useState('');
  const [devices, setDevices] = useState<{ id: string; label: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const action = async (task: () => Promise<unknown>, success: string) => { setBusy(true); try { await task(); notify(success); } catch (e) { notify(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); } };
  useEffect(() => {
    void api<Preferences>('/preferences').then(setPreferences);
    void api<{ configured: boolean }>('/credentials').then(v => setConfigured(v.configured));
    void api<SyncStatus>('/sync/status').then(value => { setSync(value); setUrl(value.configuration.url || ''); });
    if (bootstrap.mode === 'web') void api<{ items: { id: string; label: string }[] }>('/auth/devices').then(v => setDevices(v.items));
  }, [bootstrap.mode]);
  return <div className="settings-page"><div className="page-title"><div><span className="eyebrow">MAKE IT YOURS</span><h1>设置</h1><p>你的播放器，按你的习惯。</p></div></div>
    <section className="settings-section"><h2><Palette size={20} /> 外观与播放</h2><div className="settings-fields"><label>界面主题<select value={preferences.theme} onChange={e => { const theme = e.target.value as Preferences['theme']; setPreferences({ ...preferences, theme }); applyTheme(theme); }}><option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></select></label><label>默认音量<input type="number" min="0" max="100" value={preferences.volume} onChange={e => setPreferences({ ...preferences, volume: Number(e.target.value) })} /></label>
      {bootstrap.capabilities.downloads && <><label>下载目录<input placeholder="留空使用应用媒体目录" value={preferences.download_dir} onChange={e => setPreferences({ ...preferences, download_dir: e.target.value })} /></label><label>并发任务<input type="number" min="1" max="8" value={preferences.max_concurrent} onChange={e => setPreferences({ ...preferences, max_concurrent: Number(e.target.value) })} /></label></>}
      <button className="primary" disabled={busy} onClick={() => void action(() => send('/preferences', preferences, 'PUT'), '设置已保存')}><Check size={16} /> 保存设置</button></div></section>
    <section className="settings-section"><h2><KeyRound size={20} /> B 站凭据</h2><p className="muted">{configured ? '本端已配置凭据' : '尚未配置凭据'}。每端独立保存，凭据不会通过歌单同步。</p><label>导入 Netscape Cookie<textarea rows={5} value={cookies} onChange={e => setCookies(e.target.value)} placeholder="# Netscape HTTP Cookie File" autoComplete="off" spellCheck={false} /></label><div className="inline-actions"><button className="primary" disabled={busy || !cookies.trim()} onClick={() => void action(async () => { await send('/credentials', { cookies }, 'PUT'); setCookies(''); setConfigured(true); }, '凭据已加密保存')}>保存凭据</button><button disabled={busy} onClick={() => void action(async () => { const result = await send<{ logged_in: boolean; name: string }>('/credentials/test', {}); if (!result.logged_in) throw new Error('凭据未登录或已失效'); notify(`已登录：${result.name}`); }, '检查完成')}>检查有效性</button><button onClick={() => void action(async () => { await send('/credentials', { cookies: '' }, 'PUT'); setConfigured(false); }, '本端凭据已清除')}>清除</button></div></section>
    <section className="settings-section"><h2><Cloud size={20} /> {bootstrap.mode === 'desktop' ? '资料自动同步' : '桌面设备接入'}</h2>{bootstrap.mode === 'desktop' ? <><p className="muted">同步收藏、歌单与播放记录。本地文件和路径保留在这台电脑。</p><label>私有云地址<input value={url} onChange={e => setUrl(e.target.value)} placeholder="https://music.example.com" /></label><label>设备令牌<input type="password" autoComplete="off" value={deviceToken} onChange={e => setDeviceToken(e.target.value)} placeholder="在 Web 设置页签发；留空保留原令牌" /></label><p className="muted">状态：{sync?.state || '未配置'} · 待同步 {sync?.pending || 0} 项</p><div className="inline-actions"><button className="primary" disabled={busy} onClick={() => void action(async () => { await send('/sync/configuration', { url, device_token: deviceToken, enabled: true }, 'PUT'); setDeviceToken(''); setSync(await send('/sync/run', {})); }, '同步设置已保存')}>启用并立即同步</button><button onClick={() => void action(() => send('/sync/configuration', { url, enabled: false }, 'PUT'), '自动同步已关闭')}>关闭同步</button></div></> : <><p className="muted">签发令牌后，复制到桌面端的同步设置中。令牌仅在生成时显示。</p><button className="primary" onClick={() => void action(async () => { const result = await send<{ token: string }>('/auth/devices', { label: '我的桌面设备' }); setNewToken(result.token); setDevices((await api<{ items: { id: string; label: string }[] }>('/auth/devices')).items); }, '设备令牌已签发')}>签发设备令牌</button>{newToken && <label>新令牌<input readOnly type="text" value={newToken} onFocus={e => e.target.select()} /></label>}{devices.map(device => <div className="device-row" key={device.id}><Monitor size={18} /><span>{device.label}</span><button onClick={() => void action(async () => { await api(`/auth/devices/${device.id}`, { method: 'DELETE' }); setDevices(devices.filter(d => d.id !== device.id)); }, '设备令牌已撤销')}>撤销</button></div>)}</>}</section>
    {bootstrap.capabilities.cloud_archive && <CloudDrives />}
    <BackupSettings desktop={bootstrap.mode === 'desktop'} version={bootstrap.version} />
  </div>;
}
