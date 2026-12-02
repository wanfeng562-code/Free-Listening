"""Regression checks against V1 production methods, with an isolated real database."""
import pytest

from Project.core.database import DatabaseManager


@pytest.fixture
def legacy_db(tmp_path, monkeypatch):
    monkeypatch.setattr(DatabaseManager, '_instance', None)
    monkeypatch.setattr(DatabaseManager, '_db_path', str(tmp_path / 'legacy.sqlite3'))
    database = DatabaseManager()
    try:
        yield database
    finally:
        database.close()


def test_repeat_import_preserves_real_playlist_references(legacy_db):
    media = {'title': 'before', 'file_path': 'isolated/song.m4a', 'duration': 30}
    first = legacy_db.add_media(media)
    playlist = legacy_db.create_playlist('mixed')
    legacy_db.add_to_playlist(playlist, first)
    assert legacy_db.add_media({**media, 'title': 'after'}) == first
    rows = legacy_db.get_playlist_items(playlist)
    assert len(rows) == 1 and rows[0]['title'] == 'after'


def test_real_deletes_remove_local_and_online_associations(legacy_db):
    local = legacy_db.add_media({'title': 'local', 'file_path': 'isolated/local.m4a'})
    online = legacy_db.add_online_media({'title': 'online', 'page_url': 'https://www.bilibili.com/video/BV1234567890'})
    playlist = legacy_db.create_playlist('mixed')
    legacy_db.add_to_playlist(playlist, local)
    legacy_db.add_online_to_playlist(playlist, online)
    assert [row['is_online'] for row in legacy_db.get_playlist_items(playlist)] == [0, 1]
    legacy_db.delete_media(local)
    assert len(legacy_db.get_playlist_items(playlist)) == 1
    legacy_db.delete_online_media(online)
    assert legacy_db.conn.execute('SELECT COUNT(*) FROM playlist_items').fetchone()[0] == 0
    local = legacy_db.add_media({'title': 'another', 'file_path': 'isolated/another.flac'})
    legacy_db.add_to_playlist(playlist, local)
    legacy_db.delete_playlist(playlist)
    assert legacy_db.conn.execute('SELECT COUNT(*) FROM playlist_items').fetchone()[0] == 0


def test_selected_online_format_reaches_real_worker_options():
    from Project.services.online_stream_worker import OnlineStreamWorker
    worker = OnlineStreamWorker({'bvid': 'BV1234567890'}, cookies_file='', chosen_format={'format_id': '30280'})
    assert worker._build_ydl_opts()['format'] == '30280'
