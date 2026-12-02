import httpx
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.contracts import MediaInput, PlaylistInput, Source, SyncConfiguration
from freelisten.database import Store
from freelisten.security import Vault
from freelisten.sync import SyncClient


def test_two_devices_sync_through_real_cloud_api_and_recover_offline(tmp_path):
    app = create_app(Settings(mode="web", data_dir=tmp_path / "cloud", password_hash=PasswordHasher().hash("password"), secure_cookies=False))
    with TestClient(app) as cloud:
        cloud.post("/api/v1/auth/login", json={"password": "password"})
        token = cloud.post("/api/v1/auth/devices", json={"label": "two-device-test"}).json()["token"]

        def handle(request):
            response = cloud.request(request.method, request.url.path + ("?" + request.url.query.decode() if request.url.query else ""), content=request.content, headers=dict(request.headers))
            return httpx.Response(response.status_code, content=response.content, headers=dict(response.headers))

        transport = httpx.MockTransport(handle)
        left = Store(tmp_path / "left/library.sqlite3")
        right = Store(tmp_path / "right/library.sqlite3")
        try:
            clients = [SyncClient(left, Vault(tmp_path / "left")), SyncClient(right, Vault(tmp_path / "right"))]
            for client in clients:
                client.configure(SyncConfiguration(url="https://cloud.test", device_token=token, enabled=True))
            item = MediaInput(title="同步测试", sources=[Source(kind="bilibili", page_url="https://www.bilibili.com/video/BV1234567890", bvid="BV1234567890")]).model_dump(mode="json")
            left.put("media", item)
            playlist = PlaylistInput(name="我的歌单", items=[item["id"]]).model_dump(mode="json")
            left.put("playlist", playlist)
            assert clients[0].once(transport)["state"] == "idle"
            assert clients[1].once(transport)["state"] == "idle"
            assert right.get("playlist", playlist["id"])["items"] == [item["id"]]
            right.put("media", {**item, "artist": "离线修改"})

            def offline(request):
                raise httpx.ConnectError("offline", request=request)

            assert clients[1].once(httpx.MockTransport(offline))["state"] == "offline"
            assert right.pending()
            assert clients[1].once(transport)["state"] == "idle"
            clients[0].once(transport)
            assert left.get("media", item["id"])["artist"] == "离线修改"
            assert not right.pending()
        finally:
            left.close(); right.close()
