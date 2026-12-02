from fastapi.testclient import TestClient

from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.contracts import MediaInput, Source


def test_pages_totals_and_queue_share_order_filters_and_compact_metadata(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, desktop_token="fixture"))
    with TestClient(app, headers={"Authorization": "Bearer fixture"}) as client:
        def insert(title, kind, sources, favorite=True):
            media = MediaInput(title=title, kind=kind, album="mix_100%", favorite=favorite,
                               cover_url="data:image/png;base64,abc", lyrics="embedded",
                               sources=[Source(kind=source) for source in sources])
            app.state.store.put("media", media.model_dump(mode="json"))
            return str(media.id)

        local = insert("local audio", "audio", ["local"])
        mixed = insert("mixed video", "video", ["local", "bilibili"])
        video = insert("local video", "video", ["local"])
        online = [insert(f"online {i}", "video", ["bilibili"]) for i in range(107)]
        insert("unliked", "audio", ["bilibili"], favorite=False)
        removed = insert("removed", "audio", ["local", "bilibili"])
        assert client.delete(f"/api/v1/media/{removed}").is_success

        for filters, expected in [
            ({"source": "local"}, [video, mixed, local]),
            ({"source": "local", "media_kind": "audio"}, [mixed, local]),
            ({"source": "local", "media_kind": "video"}, [video, mixed]),
            ({"source": "bilibili", "media_kind": "audio"}, [*reversed(online), mixed]),
            ({}, [*reversed(online), video, mixed, local]),
        ]:
            params = {"favorite": "true", "q": "_100%", **filters}
            page = client.get("/api/v1/media", params={**params, "limit": 2}).json()
            assert page["total"] == len(expected)
            assert [m["id"] for m in page["items"]] == expected[:2]
            queue = client.get("/api/v1/media/queue", params=params).json()["items"]
            assert [m["id"] for m in queue] == expected
            assert all(m["cover_url"] == m["lyrics"] == "" for m in queue)
        assert client.get(f"/api/v1/media/{mixed}").json()["lyrics"] == "embedded"
