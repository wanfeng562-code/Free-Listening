import { useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { api, saveFile, send } from '../api';

interface Counts { imported: number; skipped: number }
interface MigrationReport extends Counts { backup: string; anomalies: unknown[] }
interface Download { id: string; title: string; status: string; download_time: string; url: string }
interface Downloads { items: Download[]; total: number }

export function BackupSettings({ desktop, version }: { desktop: boolean; version: string }) {
  const [root, setRoot] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [backupDir, setBackupDir] = useState('');
  const [page, setPage] = useState<number | null>(null);
  const [history, setHistory] = useState<Downloads | null>(null);
  const [revision, setRevision] = useState(0);
  const pageSize = 20;

  useEffect(() => {
    if (!desktop || page === null) return;
    let active = true;
    setHistory(null);
    void api<Downloads>('/data/download-history?offset=' + page * pageSize + '&limit=' + pageSize)
      .then(value => { if (active) setHistory(value); })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : String(reason)); });
    return () => { active = false; };
  }, [desktop, page, revision]);

  async function perform(action: () => Promise<string>) {
    setBusy(true); setMessage(''); setError(''); setBackupDir('');
    try { setMessage(await action()); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }

  async function restore(file: File) {
    let data: unknown;
    try { data = JSON.parse((await file.text()).replace(/^\uFEFF/, '')); }
    catch { throw new Error('文件不是有效的 JSON，请选择自由听导出的资料备份或歌单。'); }
    const result = await send<Counts>('/data/import', data);
    setRevision(value => value + 1);
    return '恢复完成，写入 ' + result.imported + ' 项，相同或较新的记录跳过 ' + result.skipped + ' 项。';
  }

  async function migrate() {
    const result = await send<MigrationReport>('/data/migrate-v1', { path: root });
    setBackupDir(result.backup); setRevision(value => value + 1);
    return '迁移完成，新增 ' + result.imported + ' 项，已迁移 ' + result.skipped + ' 项，待核对 ' + result.anomalies.length + ' 项。';
  }

  return <section className="settings-section">
    <h2><ShieldCheck size={20} /> 备份与迁移</h2>
    {desktop && <p className="muted">还原网盘归档需要桌面数据库中的文件编号。换机前请退出应用，另存本机数据目录。资料 JSON 仅包含媒体资料、歌单和历史。</p>}
    <div className="inline-actions">
      <button disabled={busy} onClick={() => void perform(async () => {
        saveFile('freelisten-backup.json', JSON.stringify(await api('/data/export'), null, 2));
        return '资料备份已导出。';
      })}>导出资料备份</button>
      <label className="file-button">导入资料备份<input disabled={busy} hidden type="file" accept=".json" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = '';
        if (file) void perform(() => restore(file));
      }} /></label>
    </div>
    {desktop && <>
      <label>V1 项目目录<input value={root} onChange={event => setRoot(event.target.value)} placeholder="包含 data/media_library.db 的项目根目录" /></label>
      <div className="inline-actions">
        <button disabled={busy || !root.trim()} onClick={() => void perform(migrate)}>备份并迁移 V1 数据</button>
        <button aria-expanded={page !== null} onClick={() => setPage(page === null ? 0 : null)}>{page === null ? '查看旧下载历史' : '收起下载历史'}</button>
      </div>
      {page !== null && history && <div>
        <h3>V1 下载历史（{history.total} 条）</h3>
        {history.items.map(item => <div key={item.id} className="device-row">
          {item.url ? <a href={item.url} target="_blank" rel="noreferrer">{item.title}</a> : <span>{item.title}</span>}
          <small>{item.status} · {item.download_time}</small>
        </div>)}
        {history.total > pageSize && <div className="pagination">
          <button disabled={page === 0} onClick={() => setPage(page - 1)}>上一页</button>
          <span>第 {page + 1} 页</span>
          <button disabled={(page + 1) * pageSize >= history.total} onClick={() => setPage(page + 1)}>下一页</button>
        </div>}
      </div>}
    </>}
    {message && <p role="status">{message}</p>}
    {backupDir && <p>备份和迁移报告保存在 <code>{backupDir}</code></p>}
    {error && <p className="error-text" role="alert">{error}</p>}
    <p className="settings-note">FreeListen {version}</p>
  </section>;
}
