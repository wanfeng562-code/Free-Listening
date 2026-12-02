from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from freelisten.contracts import MediaInput, PlayRecord, PlaylistInput, Source, SyncOperation
from freelisten.database import Entity, PlaylistItem
from freelisten.errors import DomainError


def media(title="test"):
    return MediaInput(title=title, sources=[Source(kind="local")]).model_dump(mode="json")


def test_updating_media_keeps_playlist_reference(store):
    item = store.put("media", media())
    playlist = PlaylistInput(name="混合收藏", items=[item["id"]]).model_dump(mode="json")
    store.put("playlist", playlist)
    store.put("media", {**media("changed"), "id": item["id"]})
    with store.transaction() as s:
        assert s.scalar(select(PlaylistItem.media_id)) == item["id"]
        assert s.scalar(text("PRAGMA foreign_keys")) == 1
    assert store.get("playlist", playlist["id"])["items"] == [item["id"]]


def test_concurrent_real_repository_writes(store):
    def write(i):
        return store.put("media", media(f"track-{i}"))["id"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(write, range(80)))
    assert len(set(ids)) == store.list("media")["total"] == 80


def test_playlist_entry_ids_survive_reordering_and_sync(store, cloud):
    a, b = store.put("media", media("a")), store.put("media", media("b"))
    playlist = store.put("playlist", PlaylistInput(name="entries", items=[a["id"], b["id"], a["id"]]).model_dump(mode="json"))
    original = playlist["entry_ids"]
    assert len(set(original)) == 3
    changed = store.put("playlist", {"id": playlist["id"], "name": "entries", "items": [b["id"], a["id"], a["id"]]})
    assert changed["entry_ids"] == [original[1], original[0], original[2]]
    results = cloud.push([SyncOperation.model_validate(op) for op in store.pending()])
    store.apply_remote([], results)
    assert cloud.get("playlist", playlist["id"])["entry_ids"] == changed["entry_ids"]
    with cloud.transaction() as s:
        assert list(s.scalars(select(PlaylistItem.id).order_by(PlaylistItem.position))) == changed["entry_ids"]


def test_out_of_order_play_snapshots_do_not_reduce_statistics(cloud):
    play = PlayRecord(title="music", seconds_played=40, position_ms=40000).model_dump(mode="json")
    cloud.put("play", play)
    cloud.put("play", {**play, "seconds_played": 10, "position_ms": 10000})
    result = cloud.get("play", play["id"])
    assert result["seconds_played"] == 40 and result["position_ms"] == 40000


def test_invalid_playlist_rolls_back_entity_and_outbox(store):
    with pytest.raises(DomainError):
        store.put("playlist", PlaylistInput(name="broken", items=[uuid4()]).model_dump(mode="json"))
    assert store.list("playlist")["total"] == 0
    assert store.pending() == []


def test_offline_edits_coalesce_and_sync_are_idempotent(store, cloud):
    item = media()
    store.put("media", item)
    store.put("media", {**item, "title": "edited offline"})
    pending = store.pending()
    assert len(pending) == 1
    operations = [SyncOperation.model_validate(op) for op in pending]
    first = cloud.push(operations)
    assert cloud.push(operations) == first
    store.apply_remote([], first)
    assert store.pending() == []
    assert cloud.list("media")["total"] == 1
    assert cloud.get("media", item["id"])["title"] == "edited offline"


def test_playlist_conflict_keeps_both_versions(cloud):
    item = cloud.put("media", media())
    original = PlaylistInput(name="original", items=[item["id"]]).model_dump(mode="json")
    first = cloud.put("playlist", original)
    cloud.put("playlist", {**original, "name": "server edit"}, first["revision"])
    op = SyncOperation(entity="playlist", entity_id=original["id"], base_revision=first["revision"], payload={**original, "name": "offline edit"})
    response = cloud.push([op])[0]
    assert response["status"] == "conflict"
    assert cloud.get("playlist", original["id"])["name"] == "server edit"
    assert cloud.get("playlist", response["id"])["name"] == "offline edit（冲突副本）"
    assert cloud.push([op])[0] == response
    assert cloud.list("playlist")["total"] == 2


def test_delete_wins_over_stale_offline_update(store, cloud):
    item = media()
    store.put("media", item)
    receipt = cloud.push([SyncOperation.model_validate(op) for op in store.pending()])
    store.apply_remote([], receipt)
    cloud.delete("media", item["id"])
    store.put("media", {**item, "title": "stale edit"})
    receipts = cloud.push([SyncOperation.model_validate(op) for op in store.pending()])
    store.apply_remote([], receipts)
    assert store.get("media", item["id"], include_deleted=True)["deleted"]
    assert store.pending() == []


def test_local_paths_and_credentials_never_enter_sync(store, tmp_path):
    item = store.put("media", media())
    store.attach_location(item["id"], tmp_path / "private.m4a")
    store.set_setting("cookie", "secret-cookie")
    payload = str(store.pending()) + str(store.export())
    assert str(tmp_path) not in payload
    assert "secret-cookie" not in payload


def test_pagination_and_literal_search(store):
    for title in ["100% music", "100 other", "underscore_a", "underscoreXa"]:
        store.put("media", media(title))
    assert store.list("media", q="100%")["total"] == 1
    assert store.list("media", q="underscore_")["total"] == 1
    assert len(store.list("media", offset=2, limit=1)["items"]) == 1


def test_play_session_identifier_is_stable(cloud):
    play = PlayRecord(title="same title", seconds_played=10).model_dump(mode="json")
    cloud.put("play", play)
    cloud.put("play", {**play, "seconds_played": 20})
    assert cloud.list("play")["total"] == 1
    assert cloud.list("play")["items"][0]["seconds_played"] == 20


def test_edit_during_sync_rebases_own_acknowledgement(store, cloud):
    item = media()
    store.put("media", item)
    old = [SyncOperation.model_validate(op) for op in store.pending()]
    store.put("media", {**item, "title": "edited while sending"})
    store.apply_remote([], cloud.push(old))
    assert store.pending()[0]["base_revision"] > 0
    assert store.get("media", item["id"])["title"] == "edited while sending"
    final = cloud.push([SyncOperation.model_validate(op) for op in store.pending()])
    store.apply_remote([], final)
    assert store.pending() == []
    assert cloud.get("media", item["id"])["title"] == "edited while sending"
