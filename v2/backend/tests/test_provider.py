from pathlib import Path
import asyncio

import httpx
import pytest

from freelisten.errors import DomainError
from freelisten.playback import open_cdn_stream
from freelisten.provider import Provider
from freelisten.security import Vault


def provider_with_api(tmp_path: Path):
    provider = Provider(Vault(tmp_path))

    def api(endpoint, params):
        if endpoint.endswith("/view"):
            return {"bvid": "BV13x41117TL", "title": "Multipart", "duration": 30, "pages": [{"page": 1, "cid": 101, "duration": 10, "part": "one"}, {"page": 2, "cid": 202, "duration": 20, "part": "two"}]}
        assert params["cid"] == "202"
        return {"timelength": 20000, "dash": {
            "audio": [{"id": identifier, "bandwidth": bandwidth, "codecs": "mp4a.40.2", "baseUrl": f"https://test.bilivideo.com/audio-{identifier}"} for identifier, bandwidth in ((30216, 64000), (30280, 256000))],
            "video": [{"id": identifier, "height": height, "bandwidth": height * 1000, "codecs": "avc1", "baseUrl": f"https://test.bilivideo.com/video-{identifier}"} for identifier, height in ((64, 720), (80, 1080))],
        }}

    provider.api = api
    return provider


def test_primary_resolution_preserves_part_and_selected_quality(tmp_path):
    provider = provider_with_api(tmp_path)
    low = provider.extract("https://www.bilibili.com/video/BV13x41117TL?p=2", "audio", "30216")
    assert low["cid"] == "202" and low["streams"][0]["url"].endswith("30216")
    assert low["download_info"]["id"].endswith("_p2")
    video = provider.extract("https://www.bilibili.com/video/BV13x41117TL?p=2", "video", "720p")
    assert video["streams"][0]["url"].endswith("64")
    assert video["streams"][1]["url"].endswith("30280")
    with pytest.raises(DomainError, match="音轨"):
        provider.extract("https://www.bilibili.com/video/BV13x41117TL?p=2", "audio", "99999")


def test_selected_dash_track_uses_only_trusted_backups(tmp_path):
    provider = provider_with_api(tmp_path)
    original_api = provider.api
    first, second = "https://first.bilivideo.com/track", "https://second.bilivideo.cn/track"

    def api(endpoint, params):
        result = original_api(endpoint, params)
        if "dash" in result:
            track = result["dash"]["audio"][-1]
            track.update(baseUrl="https://bad.bilivideo.com:8082/track", backupUrl=[
                "https://unrelated.invalid/track", first, first], backup_url=["//second.bilivideo.cn/track"])
        return result

    provider.api = api
    result = provider.extract("https://www.bilibili.com/video/BV13x41117TL?p=2", "audio", "best")
    assert result["streams"][0]["url"] == first
    assert result["streams"][0]["backup_urls"] == [second]
    assert result["download_info"]["formats"][0]["url"] == first


@pytest.mark.parametrize("failure", ["redirect", "timeout", "expired", "unavailable"])
def test_stream_retries_trusted_backup_and_remembers_it_for_seek(failure):
    primary, backup = "https://first.bilivideo.com/audio", "https://other.bilivideo.cn/audio"
    item = {"url": primary, "backup_urls": [backup]}
    calls = []

    def send(request):
        url = str(request.url)
        calls.append((request.method, url))
        assert request.headers["Range"] == "bytes=0-1"
        if url == primary:
            if failure == "redirect":
                return httpx.Response(302, headers={"Location": "http://untrusted.invalid/audio"})
            if failure == "timeout":
                raise httpx.ConnectTimeout("fixture")
            return httpx.Response(403 if failure == "expired" else 503)
        assert url == backup and "cookie" not in request.headers
        return httpx.Response(206, headers={"Content-Range": "bytes 0-1/20"})

    async def check():
        headers = {"Range": "bytes=0-1", "Cookie": "fixture=1"}
        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            for method in ("GET", "HEAD"):
                response = await open_cdn_stream(client, item, method, headers)
                assert response.status_code == 206 and response.headers["Content-Range"] == "bytes 0-1/20"
                await response.aclose()
    asyncio.run(check())
    assert calls == [("GET", primary), ("GET", backup), ("HEAD", backup)]
