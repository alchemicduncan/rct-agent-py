from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Protocol


class RawRpcClient(Protocol):
    """Minimal raw JSON-RPC capability needed by snapshot collectors, exporters, and reporters."""

    def call_raw(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]: ...


class ParkSaveExporter(Protocol):
    """Minimal session capability needed to export a temporary `.park` snapshot."""

    def export_save(self, client: RawRpcClient, save_dir: Path, filename_stem: str) -> Path | None: ...


def _workspace_roots() -> list[Path]:
    here = Path(__file__).resolve()
    roots: list[Path] = [Path.cwd()]
    for parent in here.parents[:5]:
        if parent not in roots:
            roots.append(parent)
    return roots


def render_park_screenshot(
    park_path: Path,
    output_png: Path,
    *,
    zoom: int = 2,
    rotation: int = 0,
    weather: int = 1,
    timeout: float = 30.0,
) -> Path | None:
    """Render a giant full-park PNG overview of a saved `.park` file using OpenRCT2's screenshot CLI."""
    if not park_path.is_file():
        return None

    candidates: list[Path] = []
    if os.environ.get("OPENRCT2_GUI_BIN"):
        candidates.append(Path(os.environ["OPENRCT2_GUI_BIN"]).expanduser())
    candidates.append(Path("/Applications/OpenRCT2.app/Contents/MacOS/OpenRCT2"))
    for root in _workspace_roots():
        candidates.append(root / "OpenRCT2" / "build" / "OpenRCT2.app" / "Contents" / "MacOS" / "OpenRCT2")
    found = shutil.which("openrct2")
    if found:
        candidates.append(Path(found))

    binary = next((c for c in candidates if c.is_file()), None)
    if binary is None:
        return None

    output_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(binary),
        "screenshot",
        str(park_path),
        str(output_png),
        "giant",
        str(max(0, zoom)),
        str(rotation & 3),
        f"--weather={weather}",
    ]
    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if res.returncode == 0 and output_png.is_file() and output_png.stat().st_size > 0:
            return output_png
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def find_magick_bin() -> Path | None:
    """Locate ImageMagick (`magick` or `convert`) for timelapse frame styling and GIF assembly."""
    for name in ("magick", "convert"):
        found = shutil.which(name)
        if found:
            return Path(found)
    for candidate in (Path("/opt/homebrew/bin/magick"), Path("/usr/local/bin/magick")):
        if candidate.is_file():
            return candidate
    return None


def find_monospace_font() -> str | None:
    """Return a crisp monospace font path for ImageMagick HUD annotations if present."""
    candidates = (
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/SFNSMono.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    )
    for font in candidates:
        if Path(font).is_file():
            return font
    return None


def annotate_timelapse_frame(
    input_png: Path,
    output_png: Path,
    *,
    label: str = "",
    max_width: int = 1200,
    timeout: float = 30.0,
) -> Path | None:
    """Resize a raw giant park screenshot onto a dark backdrop and stamp an optional HUD caption bar."""
    if not input_png.is_file():
        return None

    output_png.parent.mkdir(parents=True, exist_ok=True)
    magick = find_magick_bin()
    if magick is None:
        shutil.copy2(input_png, output_png)
        return output_png

    cmd: list[str] = [
        str(magick),
        str(input_png),
        "-background",
        "#10151e",
        "-alpha",
        "remove",
        "-alpha",
        "off",
        "-resize",
        f"{max(320, max_width)}x>",
    ]
    clean_label = " ".join(label.splitlines()).strip()
    if clean_label:
        cmd.extend(["-gravity", "South", "-background", "#0d1117", "-splice", "0x38"])
        font = find_monospace_font()
        if font is not None:
            cmd.extend(["-font", font])
        cmd.extend(["-fill", "#e6edf3", "-pointsize", "16", "-annotate", "+0+10", clean_label])
    cmd.append(str(output_png))

    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if res.returncode == 0 and output_png.is_file() and output_png.stat().st_size > 0:
            return output_png
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def build_timelapse_gif(
    frame_paths: list[Path],
    output_gif: Path,
    *,
    fps: float = 5.0,
    final_hold_ms: int = 2500,
    timeout: float = 180.0,
) -> Path | None:
    """Compile ordered PNG frames into an optimized looping animated GIF using ImageMagick."""
    valid_frames = [p for p in frame_paths if p.is_file() and p.stat().st_size > 0]
    if not valid_frames:
        return None

    magick = find_magick_bin()
    if magick is None:
        return None

    safe_fps = max(0.5, min(30.0, fps))
    frame_delay_cs = max(3, round(100.0 / safe_fps))
    hold_delay_cs = max(frame_delay_cs, round(final_hold_ms / 10.0))

    output_gif.parent.mkdir(parents=True, exist_ok=True)
    cmd: list[str] = [str(magick), "-dispose", "None", "-delay", str(frame_delay_cs)]
    if len(valid_frames) > 1:
        cmd.extend(str(p) for p in valid_frames[:-1])
    cmd.extend(["-delay", str(hold_delay_cs), str(valid_frames[-1])])
    cmd.extend(["-loop", "0", "-fuzz", "2%", "-layers", "OptimizePlus", "-colors", "256", str(output_gif)])

    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if res.returncode == 0 and output_gif.is_file() and output_gif.stat().st_size > 0:
            return output_gif
    except (OSError, subprocess.SubprocessError):
        return None
    return None


class TimelapseRecorder:
    """Captures styled OpenRCT2 park overview frames across headless turns and compiles a sped-up GIF."""

    def __init__(
        self,
        *,
        frames_dir: Path | None = None,
        zoom: int = 2,
        rotation: int = 0,
        weather: int = 1,
        max_width: int = 1200,
        fps: float = 5.0,
        final_hold_ms: int = 2500,
        keep_frames: bool = False,
    ) -> None:
        self._owns_dir = frames_dir is None
        self.frames_dir = frames_dir if frames_dir is not None else Path(tempfile.mkdtemp(prefix="openrct2-timelapse-"))
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self.zoom = max(0, zoom)
        self.rotation = rotation & 3
        self.weather = weather
        self.max_width = max(320, max_width)
        self.fps = max(0.5, min(30.0, fps))
        self.final_hold_ms = max(200, final_hold_ms)
        self.keep_frames = keep_frames
        self.frame_paths: list[Path] = []

    def capture_from_park_file(self, park_path: Path, *, label: str = "") -> Path | None:
        """Render and style a timelapse frame from an already-saved `.park` file."""
        idx = len(self.frame_paths)
        raw_png = self.frames_dir / f"raw_{idx:04d}.png"
        frame_png = self.frames_dir / f"frame_{idx:04d}.png"
        try:
            rendered = render_park_screenshot(
                park_path,
                raw_png,
                zoom=self.zoom,
                rotation=self.rotation,
                weather=self.weather,
            )
            if rendered is None:
                return None
            styled = annotate_timelapse_frame(
                rendered,
                frame_png,
                label=label,
                max_width=self.max_width,
            )
            if styled is None:
                return None
            self.frame_paths.append(styled)
            return styled
        finally:
            with contextlib.suppress(OSError):
                if raw_png.exists():
                    raw_png.unlink()

    def capture_live(
        self,
        client: RawRpcClient,
        session: ParkSaveExporter,
        *,
        label: str = "",
    ) -> Path | None:
        """Export a temporary `.park` snapshot from the live headless session and record a frame."""
        tmp_save = session.export_save(client, self.frames_dir, "_timelapse_snap")
        if tmp_save is None:
            return None
        try:
            return self.capture_from_park_file(tmp_save, label=label)
        finally:
            with contextlib.suppress(OSError):
                if tmp_save.exists():
                    tmp_save.unlink()

    def compile_gif(self, output_gif: Path) -> Path | None:
        """Compile all captured frames into `output_gif`."""
        return build_timelapse_gif(
            self.frame_paths,
            output_gif,
            fps=self.fps,
            final_hold_ms=self.final_hold_ms,
        )

    def cleanup(self) -> None:
        if not self.keep_frames and self._owns_dir:
            shutil.rmtree(self.frames_dir, ignore_errors=True)
