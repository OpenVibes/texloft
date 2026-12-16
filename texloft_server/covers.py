"""Cover thumbnails (page 1 of a PDF) and figure thumbnails the press didn't send.

Covers are drawn here with `pdftoppm` when the server has it; otherwise the press is asked (`thumb`). Work runs
in one background thread so no request waits for it.
"""

from __future__ import annotations

import io
import queue
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .hub import Offline, PressError, Timeout
from .store.paths import stem

if TYPE_CHECKING:
    from .core import Core

MAX_SIDE = 480


def to_webp(png: bytes) -> tuple[bytes, str]:
    from PIL import Image

    im = Image.open(io.BytesIO(png))
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    im.convert("RGB").save(out, "WEBP", quality=80)
    return out.getvalue(), "image/webp"


def render_cover(pdf: bytes) -> tuple[bytes, str] | None:
    exe = shutil.which("pdftoppm")
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "in.pdf"
        src.write_bytes(pdf)
        try:
            subprocess.run([exe, "-png", "-r", "60", "-f", "1", "-l", "1", "-singlefile", str(src), str(Path(d) / "out")],
                           check=True, timeout=60, capture_output=True)
            return to_webp((Path(d) / "out.png").read_bytes())
        except (subprocess.SubprocessError, OSError, ValueError):
            return None


class Covers:
    def __init__(self, core: "Core"):
        self.core = core
        self.q: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.busy = 0

    def _go(self, job: tuple[str, Any]) -> None:
        with self.lock:
            self.busy += 1
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, name="texloft-covers", daemon=True)
                self.thread.start()
        self.q.put(job)

    def want(self, pdf_sha: str | None) -> None:
        if pdf_sha and not self.core.blobs.has_thumbs([pdf_sha], "cover"):
            self._go(("cover", pdf_sha))

    def want_figure(self, cid: int, abs_: str, sha: str) -> None:
        if not self.core.blobs.has_thumbs([sha], "figure"):
            self._go(("figure", (cid, abs_, sha)))

    def idle(self) -> bool:
        return self.busy == 0

    def _loop(self) -> None:
        while True:
            try:
                kind, arg = self.q.get(timeout=30)
            except queue.Empty:
                return
            try:
                if kind == "cover":
                    self._cover(arg)
                else:
                    self._figure(*arg)
            except Exception:  # noqa: BLE001 - a broken PDF only means no cover
                pass
            finally:
                with self.lock:
                    self.busy -= 1

    def _cover(self, sha: str) -> None:
        blobs = self.core.blobs
        if blobs.has_thumbs([sha], "cover"):
            return
        data = blobs.get(sha)
        got = render_cover(data) if data else None
        if got:
            blobs.put_thumb(sha, "cover", *got)
        else:
            self._ask_press_cover(sha)
        for v in self.core.db.q("SELECT project_id, user_id FROM versions WHERE pdf_sha=?", (sha,)):
            if v["project_id"]:
                self.core.updater.project_changed(v["project_id"])

    def _ask_press_cover(self, sha: str) -> None:
        for v in self.core.db.q("SELECT computer_id, dir, root FROM versions WHERE pdf_sha=?", (sha,)):
            if not self.core.hub.online(v["computer_id"]):
                continue
            try:
                res = self.core.hub.call_sync(v["computer_id"], "thumb",
                                              {"abs": f"{v['dir']}/{stem(v['root'])}.pdf", "kind": "cover"}, timeout=60)
            except (Offline, Timeout, PressError):
                continue
            if res.body:
                self.core.blobs.put_thumb(sha, "cover", res.body, res.data.get("mime") or "image/webp")
                return

    def _figure(self, cid: int, abs_: str, sha: str) -> None:
        try:
            res = self.core.hub.call_sync(cid, "thumb", {"abs": abs_, "kind": "figure"}, timeout=60)
        except (Offline, Timeout, PressError):
            return
        if res.body:
            self.core.blobs.put_thumb(sha, "figure", res.body, res.data.get("mime") or "image/webp")
