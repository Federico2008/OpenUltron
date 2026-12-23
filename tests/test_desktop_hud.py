"""The HUD built once and served by Ultron's own server."""

from __future__ import annotations

import asyncio
import socket
import types
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from ultron import desktop_hud as hud  # noqa: E402


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A small frontend, an empty build folder and node/npm on the PATH."""
    front = tmp_path / "frontend"
    for f in (
        "src/a.ts",
        "public/p.png",
        "index.html",
        "node_modules/vite/bin/vite.js",
    ):
        (front / f).parent.mkdir(parents=True, exist_ok=True)
        (front / f).write_text(f)
    monkeypatch.setattr(hud, "FRONTEND", front)
    monkeypatch.setattr(hud, "BUILDS", tmp_path / "hud")
    monkeypatch.setattr(hud, "CURRENT", tmp_path / "hud" / "current")
    monkeypatch.setattr(hud.shutil, "which", lambda name: f"/bin/{name}")
    return front


class Runner:
    """Stands in for subprocess.run: writes a page, or fails."""

    def __init__(self, *codes: int) -> None:
        self.codes, self.cmds, self.envs = list(codes), [], []

    def __call__(self, cmd, env=None, **_kw):
        self.cmds.append(cmd)
        self.envs.append(env)
        code = self.codes.pop(0) if self.codes else 0
        if code == 0 and "build" in cmd:
            out = Path(cmd[cmd.index("--outDir") + 1])
            (out / "assets").mkdir(parents=True)
            (out / "index.html").write_text("<title>Ultron</title>")
            (out / "assets" / "a-1.js").write_text("1")
        return types.SimpleNamespace(returncode=code)


def test_builds_once_and_again_only_when_sources_change(tree):
    run = Runner()
    assert hud.build(run=run) and hud.build(run=run)
    assert len(run.cmds) == 1
    assert (
        run.envs[0]["ULTRON_DESKTOP_HUD"] == "1" and run.envs[0]["VITE_API_URL"] == ""
    )
    first = hud.current()
    (tree / "node_modules" / "x.js").write_text("not a source")
    assert hud.build(run=run) and len(run.cmds) == 1
    (tree / "src" / "a.ts").write_text("new")
    assert hud.build(run=run) and len(run.cmds) == 2
    assert hud.current() != first and not first.exists()


def test_failed_build_installs_packages_and_tries_again(tree):
    run = Runner(1, 0, 0)
    assert hud.build(run=run)
    assert [c[1] for c in run.cmds][1] == "install" and len(run.cmds) == 3


def test_failed_build_keeps_the_previous_one(tree):
    assert hud.build(run=Runner())
    before = hud.current()
    (tree / "src" / "a.ts").write_text("broken")
    assert hud.build(run=Runner(1, 1, 1)) is True
    assert hud.current() == before
    assert [p.name for p in hud.BUILDS.iterdir() if p.is_dir()] == [before.name]


def test_no_build_possible(tree, monkeypatch):
    assert hud.build(run=Runner(1, 1, 1)) is False
    monkeypatch.setattr(hud.shutil, "which", lambda name: None)
    assert hud.build(run=Runner()) is False
    monkeypatch.setattr(hud, "FRONTEND", tree / "missing")
    assert hud.build(run=Runner()) is False


@pytest.fixture
def page(tree):
    hud.build(run=Runner())
    (hud.BUILDS / "secret.txt").write_text("secret")

    async def api(scope, receive, send):
        from starlette.responses import PlainTextResponse

        await PlainTextResponse("api " + scope["path"])(scope, receive, send)

    return TestClient(hud.make_app(api))


def test_serves_the_page_its_files_and_the_api(page):
    r = page.get("/ultron?app=1")
    assert (
        "<title>Ultron</title>" in r.text and "no-store" in r.headers["cache-control"]
    )
    # The API's headers would block the camera and the humanoid's frame.
    assert "permissions-policy" not in r.headers and "x-frame-options" not in r.headers
    r = page.get("/assets/a-1.js")
    assert r.text == "1" and r.headers["content-type"].startswith("text/javascript")
    assert "immutable" in r.headers["cache-control"]
    assert page.get("/v1/speech/health").text == "api /v1/speech/health"
    assert page.post("/omni/v1/chat/completions").text.startswith("api /omni")
    assert page.post("/ultron").status_code == 405


@pytest.mark.parametrize(
    "path", ["/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt"]
)
def test_never_leaves_its_folder(page, path):
    assert "secret" not in page.get(path).text


def test_unbuilt_page_is_not_taken_for_the_hud(tree):
    r = TestClient(hud.make_app(None)).get("/")
    assert r.status_code == 503 and "<title>Ultron</title>" not in r.text


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_opens_a_real_port_once(tree, monkeypatch):
    import httpx

    hud.build(run=Runner())
    monkeypatch.setattr(hud, "_SERVING", {})
    port = _free_port()

    async def go():
        await hud.serve(None, port)
        await hud.serve(None, port)  # already open: nothing to do
        async with httpx.AsyncClient(trust_env=False) as c:
            for _ in range(50):
                try:
                    r = await c.get(f"http://127.0.0.1:{port}/")
                    break
                except httpx.ConnectError:
                    await asyncio.sleep(0.05)
        task = hud._SERVING[port]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return r.text

    assert "<title>Ultron</title>" in asyncio.run(go())


def test_port_held_by_another_app(tree, monkeypatch):
    monkeypatch.setattr(hud, "_SERVING", {})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        with pytest.raises(OSError):
            asyncio.run(hud.serve(None, s.getsockname()[1]))


# -- the server's routes -------------------------------------------------------------


@pytest.fixture
def server(tree, monkeypatch):
    from fastapi import FastAPI

    from ultron.server import ultron_brain

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    opened = []

    async def serve(api, port):
        if port == 5174:
            raise OSError("in use")
        opened.append(port)

    monkeypatch.setattr(hud, "serve", serve)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    client.opened = opened
    return client


def test_route_opens_only_hud_ports_for_local_callers(server):
    assert server.post("/v1/ultron/hud?port=5173").status_code == 409  # not built
    hud.build(run=Runner())
    assert server.post("/v1/ultron/hud?port=5173").json() == {"port": 5173}
    assert server.post("/v1/ultron/hud?port=9999").status_code == 400
    assert server.post("/v1/ultron/hud?port=5174").status_code == 409
    evil = {"Origin": "https://evil.example"}
    assert server.post("/v1/ultron/hud?port=5173", headers=evil).status_code == 403
    assert server.opened == [5173]


def test_omni_passes_the_reply_on_and_refuses_other_sites(server, monkeypatch):
    import httpx

    from ultron.server import ultron_brain

    seen = []

    def omni(request):
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=b"data: hi\n\n"
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        ultron_brain.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(omni)),
    )
    monkeypatch.setenv("OMNIROUTE_API_KEY", "test-key")
    url = "/omni/v1/chat/completions"
    r = server.post(url, json={"model": "m"})
    assert r.text == "data: hi\n\n"
    assert r.headers["content-type"].startswith("text/event-stream")
    assert seen[0][1] == "Bearer test-key"
    evil = {"Origin": "https://evil.example"}
    assert server.post(url, json={}, headers=evil).status_code == 403
    assert server.post(url, content="{}").status_code == 415
    assert len(seen) == 1


def test_omni_down_is_a_502(server, monkeypatch):
    import httpx

    from ultron.server import ultron_brain

    def down(request):
        raise httpx.ConnectError("refused")

    real = httpx.AsyncClient
    monkeypatch.setattr(
        ultron_brain.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(down)),
    )
    assert server.post("/omni/v1/chat/completions", json={}).status_code == 502
