import { useState } from 'react';
import { send } from '../api';

export function BatchEditor({ ids, done, notify }: { ids: string[]; done: () => void; notify: (message: string) => void }) {
  const [artist, setArtist] = useState(''); const [album, setAlbum] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  return <form className="dialog-body" onSubmit={event => { event.preventDefault(); setBusy(true); setError(''); void send<{ updated: number; errors: unknown[] }>('/media/batch-edit', { ids, artist: artist || null, album: album || null }).then(result => { notify(`已更新 ${result.updated} 个作品${result.errors.length ? `，${result.errors.length} 个需要检查` : ''}`); done(); }).catch(e => setError(e.message)).finally(() => setBusy(false)); }}>
    <p>已选择 {ids.length} 个作品。留空的字段会保留原值。</p><label>艺术家<input value={artist} onChange={e => setArtist(e.target.value)} /></label><label>专辑<input value={album} onChange={e => setAlbum(e.target.value)} /></label>{error && <p role="alert" className="error-text">{error}</p>}<div className="dialog-footer"><button className="primary" disabled={busy || (!artist && !album)}>{busy ? '保存中…' : '应用到所选作品'}</button></div>
  </form>;
}
