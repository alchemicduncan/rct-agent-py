from __future__ import annotations

import contextlib
import difflib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .client import OpenRCT2Client, OpenRCT2RpcError

SCENARIO_EXTENSIONS = {".sc4", ".sc6", ".sea", ".park"}
SIDX_MAGIC = 0x58444953  # 'SIDX'

CATEGORY_NAMES: dict[int, str] = {
    0: "beginner",
    1: "challenging",
    2: "expert",
    3: "real",
    4: "other",
    5: "dlc",
    6: "build_your_own",
    7: "competitions",
}

SOURCE_NAMES: dict[int, str] = {
    0: "rct1",
    1: "rct1aa",
    2: "rct1ll",
    3: "rct2",
    4: "rct2ww",
    5: "rct2tt",
    6: "uces",
    7: "real",
    8: "extras",
    9: "other",
}

OBJECTIVE_TYPE_NAMES: dict[int, str] = {
    0: "none",
    1: "guestsBy",
    2: "parkValueBy",
    3: "haveFun",
    4: "buildTheBest",
    5: "10Rollercoasters",
    6: "guestsAndRating",
    7: "monthlyRideIncome",
    8: "10RollercoastersLength",
    9: "finish5Rollercoasters",
    10: "repayLoanAndParkValue",
    11: "monthlyFoodIncome",
}


class ScenarioInfo(BaseModel):
    name: str
    internal_name: str = ""
    path: str
    source: str = "other"
    category: str = "other"
    objective_type: str = "unknown"
    details: str = ""


class ScenarioResolutionError(LookupError):
    """Raised when a scenario name cannot be unambiguously resolved."""

    def __init__(self, message: str, candidates: list[ScenarioInfo] | None = None) -> None:
        super().__init__(message)
        self.candidates = candidates or []


@dataclass(slots=True)
class OpenRCT2Paths:
    user_data_dir: Path
    openrct2_bin: Path | None
    openrct2_data_path: Path | None
    rct1_data_path: Path | None
    rct2_data_path: Path | None
    plugin_bundle: Path | None


def default_user_data_dir() -> Path:
    env_override = os.environ.get("OPENRCT2_USER_DATA_PATH")
    if env_override:
        return Path(env_override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "OpenRCT2"
    if sys.platform == "win32":
        return Path.home() / "Documents" / "OpenRCT2"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "OpenRCT2"
    return Path.home() / ".config" / "OpenRCT2"


def parse_openrct2_config_paths(config_path: Path) -> tuple[Path | None, Path | None]:
    """Extract (rct1_path, game_path) from OpenRCT2's config.ini if present."""
    if not config_path.is_file():
        return None, None
    try:
        text = config_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None

    def _extract(key: str) -> Path | None:
        m = re.search(rf'^\s*{re.escape(key)}\s*=\s*"?([^"\r\n]+)"?', text, re.MULTILINE)
        if not m:
            return None
        val = m.group(1).strip()
        if not val:
            return None
        p = Path(val).expanduser()
        return p if p.exists() else None

    return _extract("rct1_path"), _extract("game_path")


def _workspace_roots() -> list[Path]:
    roots: list[Path] = [Path.cwd()]
    pkg_parent = Path(__file__).resolve().parents[3]
    if pkg_parent not in roots:
        roots.append(pkg_parent)
    return roots


def detect_openrct2_paths(
    *,
    user_data_path: str | Path | None = None,
    openrct2_bin: str | Path | None = None,
    plugin_bundle: str | Path | None = None,
) -> OpenRCT2Paths:
    user_dir = Path(user_data_path).expanduser() if user_data_path else default_user_data_dir()
    rct1_path, rct2_path = parse_openrct2_config_paths(user_dir / "config.ini")

    roots = _workspace_roots()

    # Locate headless-capable OpenRCT2 binary (prefer lightweight openrct2-cli)
    resolved_bin: Path | None = None
    if openrct2_bin:
        p = Path(openrct2_bin).expanduser()
        if p.is_file():
            resolved_bin = p
    if resolved_bin is None and os.environ.get("OPENRCT2_BIN"):
        p = Path(os.environ["OPENRCT2_BIN"]).expanduser()
        if p.is_file():
            resolved_bin = p
    if resolved_bin is None:
        bin_candidates: list[Path] = []
        for root in roots:
            bin_candidates.append(root / "OpenRCT2" / "build" / "openrct2-cli")
            bin_candidates.append(root / "OpenRCT2" / "build" / "OpenRCT2.app" / "Contents" / "MacOS" / "OpenRCT2")
        bin_candidates.append(Path("/Applications/OpenRCT2.app/Contents/MacOS/OpenRCT2"))
        for exe_name in ("openrct2-cli", "openrct2"):
            found = shutil.which(exe_name)
            if found:
                bin_candidates.append(Path(found))
        for cand in bin_candidates:
            if cand.is_file():
                resolved_bin = cand
                break

    # Locate OpenRCT2 built-in data directory (g2.dat, objects, languages)
    resolved_data: Path | None = None
    data_candidates: list[Path] = []
    for root in roots:
        data_candidates.append(root / "OpenRCT2" / "build" / "OpenRCT2.app" / "Contents" / "Resources")
        data_candidates.append(root / "OpenRCT2" / "data")
    data_candidates.extend(
        [
            Path("/Applications/OpenRCT2.app/Contents/Resources"),
            Path("/usr/share/openrct2"),
            Path("/usr/local/share/openrct2"),
        ]
    )
    for cand in data_candidates:
        if cand.is_dir() and (cand / "g2.dat").is_file():
            resolved_data = cand
            break

    # Locate compiled Agent Bridge JS bundle
    resolved_plugin: Path | None = None
    if plugin_bundle:
        p = Path(plugin_bundle).expanduser()
        if p.is_file():
            resolved_plugin = p
    if resolved_plugin is None:
        plugin_candidates: list[Path] = []
        for root in roots:
            plugin_candidates.append(root / "rct-agent-bridge" / "dist" / "openrct2-agent-bridge.js")
        plugin_candidates.append(user_dir / "plugin" / "openrct2-agent-bridge.js")
        for cand in plugin_candidates:
            if cand.is_file():
                resolved_plugin = cand
                break

    return OpenRCT2Paths(
        user_data_dir=user_dir,
        openrct2_bin=resolved_bin,
        openrct2_data_path=resolved_data,
        rct1_data_path=rct1_path,
        rct2_data_path=rct2_path,
        plugin_bundle=resolved_plugin,
    )


def _read_be_str(data: bytes, offset: int) -> tuple[str, int]:
    if offset + 2 > len(data):
        raise ValueError("Unexpected EOF reading SIDX string length")
    (length,) = struct.unpack_from(">H", data, offset)
    offset += 2
    if offset + length > len(data):
        raise ValueError("Unexpected EOF reading SIDX string payload")
    raw = data[offset : offset + length]
    text = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
    return text, offset + length


def parse_scenarios_idx(idx_path: Path, *, require_exists: bool = True) -> list[ScenarioInfo]:
    """Parse OpenRCT2's binary `scenarios.idx` cache file (SIDX v4/v9)."""
    if not idx_path.is_file():
        return []
    try:
        data = idx_path.read_bytes()
    except OSError:
        return []

    if len(data) < 20:
        return []

    header_size, magic, _ver_a, _ver_b, _lang = struct.unpack_from("<IIBBH", data, 0)
    if magic != SIDX_MAGIC or header_size < 20 or header_size > len(data):
        return []

    # FileIndexHeader ends with uint32_t NumItems (followed by 4 bytes struct tail padding on 64-bit)
    # Try header_size - 8 first; if 0 on packed/32-bit layouts, fall back to header_size - 4.
    (num_items,) = struct.unpack_from("<I", data, header_size - 8)
    if num_items == 0 and header_size >= 4:
        (alt_items,) = struct.unpack_from("<I", data, header_size - 4)
        num_items = alt_items

    offset = header_size
    results: list[ScenarioInfo] = []
    for _ in range(num_items):
        if offset >= len(data):
            break
        try:
            sc_path, offset = _read_be_str(data, offset)
            # Timestamp(Q) Category(B) SourceGame(B) SourceIndex(h) ScenarioId(H)
            # ObjectiveType(B) ObjectiveArg1(B) ObjectiveArg2(q) ObjectiveArg3(H)
            fixed_fmt = ">QBBhHBBqH"
            fixed_size = struct.calcsize(fixed_fmt)
            if offset + fixed_size > len(data):
                break
            (
                _timestamp,
                category_id,
                source_id,
                _source_index,
                _scenario_id,
                obj_type_id,
                _arg1,
                _arg2,
                _arg3,
            ) = struct.unpack_from(fixed_fmt, data, offset)
            offset += fixed_size
            internal_name, offset = _read_be_str(data, offset)
            name, offset = _read_be_str(data, offset)
            details, offset = _read_be_str(data, offset)
        except (ValueError, struct.error):
            break

        if require_exists and not Path(sc_path).is_file():
            continue

        display_name = name.strip() or internal_name.strip() or Path(sc_path).stem
        results.append(
            ScenarioInfo(
                name=display_name,
                internal_name=internal_name.strip(),
                path=sc_path,
                source=SOURCE_NAMES.get(source_id, "other"),
                category=CATEGORY_NAMES.get(category_id, "other"),
                objective_type=OBJECTIVE_TYPE_NAMES.get(obj_type_id, f"type_{obj_type_id}"),
                details=details.strip(),
            )
        )
    return results


def discover_scenarios(user_data_path: str | Path | None = None) -> list[ScenarioInfo]:
    """Discover all installed RCT1, RCT2, expansion, and custom scenarios with human-readable names."""
    paths = detect_openrct2_paths(user_data_path=user_data_path)
    by_resolved_path: dict[str, ScenarioInfo] = {}

    # 1. Primary source: OpenRCT2's scenarios.idx (has exact translated names for RCT1 sc0.sc4 etc.)
    idx_entries = parse_scenarios_idx(paths.user_data_dir / "scenarios.idx", require_exists=True)
    for entry in idx_entries:
        key = str(Path(entry.path).resolve())
        by_resolved_path[key] = entry

    # 2. Fallback / supplement: scan scenario directories for any files not yet indexed
    scan_dirs: list[tuple[Path, str]] = []
    if paths.rct1_data_path:
        scan_dirs.append((paths.rct1_data_path / "Scenarios", "rct1"))
    if paths.rct2_data_path:
        scan_dirs.append((paths.rct2_data_path / "Scenarios", "rct2"))
    scan_dirs.append((paths.user_data_dir / "scenario", "other"))

    for directory, default_source in scan_dirs:
        if not directory.is_dir():
            continue
        for file_path in sorted(directory.rglob("*")):
            if not file_path.is_file() or file_path.suffix.lower() not in SCENARIO_EXTENSIONS:
                continue
            key = str(file_path.resolve())
            if key in by_resolved_path:
                continue
            by_resolved_path[key] = ScenarioInfo(
                name=file_path.stem,
                internal_name=file_path.stem,
                path=str(file_path),
                source=default_source,
                category="other",
                objective_type="unknown",
            )

    return sorted(by_resolved_path.values(), key=lambda s: (s.source, s.name.lower()))


def _normalize_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def resolve_scenario(
    query: str,
    *,
    scenarios: list[ScenarioInfo] | None = None,
    user_data_path: str | Path | None = None,
) -> ScenarioInfo:
    """Resolve a scenario by human name, filename, stem, or direct file path."""
    cleaned = query.strip()
    if not cleaned:
        raise ScenarioResolutionError("Scenario name cannot be empty.")

    # Direct file path support
    direct = Path(cleaned).expanduser()
    if direct.is_file():
        return ScenarioInfo(
            name=direct.stem,
            internal_name=direct.stem,
            path=str(direct.resolve()),
            source="file",
            category="other",
            objective_type="unknown",
        )

    catalog = scenarios if scenarios is not None else discover_scenarios(user_data_path=user_data_path)
    if not catalog:
        raise ScenarioResolutionError(
            "No scenarios found. Ensure OpenRCT2 has RCT1/RCT2 scenario paths configured in config.ini, "
            "or pass a direct path to a .sc6/.sc4/.park scenario file."
        )

    q_lower = cleaned.lower()
    q_norm = _normalize_name(cleaned)

    # 1. Exact case-insensitive match on display name, internal name, filename, or stem
    exact = [
        s
        for s in catalog
        if q_lower
        in {
            s.name.lower(),
            s.internal_name.lower(),
            Path(s.path).name.lower(),
            Path(s.path).stem.lower(),
        }
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        # Prefer exact display name match if present
        name_exact = [s for s in exact if s.name.lower() == q_lower]
        if len(name_exact) == 1:
            return name_exact[0]
        return exact[0]

    # 2. Normalized alphanumeric exact match (ignores punctuation/spaces/hyphens)
    norm_matches = [
        s
        for s in catalog
        if q_norm
        and q_norm
        in {
            _normalize_name(s.name),
            _normalize_name(s.internal_name),
            _normalize_name(Path(s.path).stem),
        }
    ]
    if len(norm_matches) == 1:
        return norm_matches[0]
    if len(norm_matches) > 1:
        return norm_matches[0]

    # 3. Prefix match on display name / stem
    prefix_matches = [
        s
        for s in catalog
        if s.name.lower().startswith(q_lower)
        or (s.internal_name and s.internal_name.lower().startswith(q_lower))
        or Path(s.path).stem.lower().startswith(q_lower)
    ]
    if len(prefix_matches) == 1:
        return prefix_matches[0]

    # 4. Substring match on display name / internal name / filename
    sub_matches = [
        s
        for s in catalog
        if q_lower in s.name.lower()
        or (s.internal_name and q_lower in s.internal_name.lower())
        or q_lower in Path(s.path).name.lower()
    ]
    if len(sub_matches) == 1:
        return sub_matches[0]
    if len(sub_matches) > 1:
        preview = "\n".join(f"  - {s.name} [{s.source}] ({Path(s.path).name})" for s in sub_matches[:12])
        raise ScenarioResolutionError(
            f"Scenario '{query}' matched {len(sub_matches)} scenarios. Please be more specific:\n{preview}",
            candidates=sub_matches,
        )

    # 5. Fuzzy close-match suggestions
    all_names = [s.name for s in catalog]
    close = difflib.get_close_matches(cleaned, all_names, n=6, cutoff=0.45)
    hint = ""
    if close:
        hint = "\nDid you mean:\n" + "\n".join(f"  - {n}" for n in close)
    raise ScenarioResolutionError(f"Scenario '{query}' not found among {len(catalog)} discovered scenarios.{hint}")


def is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def pick_free_port(host: str = "127.0.0.1", preferred: int | None = None) -> int:
    if preferred is not None and preferred > 0 and is_port_free(host, preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug or "scenario"


def _ini_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


class HeadlessOpenRCT2Session:
    """Manages an isolated headless OpenRCT2 process running a chosen scenario with the Agent Bridge plugin."""

    def __init__(
        self,
        scenario: ScenarioInfo,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        user_data_path: str | Path | None = None,
        openrct2_bin: str | Path | None = None,
        plugin_bundle: str | Path | None = None,
        allow_early_completion: bool = False,
        initial_speed: int = 2,
        keep_temp_dir: bool = False,
        log_file: Path | None = None,
    ) -> None:
        self.scenario = scenario
        self.host = host
        self.port = port if port > 0 else pick_free_port(host, preferred=9876)
        self.paths = detect_openrct2_paths(
            user_data_path=user_data_path,
            openrct2_bin=openrct2_bin,
            plugin_bundle=plugin_bundle,
        )
        self.allow_early_completion = allow_early_completion
        self.initial_speed = max(1, min(8, int(initial_speed)))
        self.keep_temp_dir = keep_temp_dir
        self.log_file = log_file

        self.temp_dir: Path | None = None
        self.proc: subprocess.Popen[bytes] | None = None
        self._log_handle: Any = None

    def _prepare_temp_user_dir(self) -> Path:
        if not self.paths.plugin_bundle or not self.paths.plugin_bundle.is_file():
            raise RuntimeError(
                "Could not locate compiled openrct2-agent-bridge.js plugin bundle. "
                "Build it with `node rct-agent-bridge/scripts/build-plugin.mjs` or pass --plugin-bundle."
            )
        if not self.paths.openrct2_bin or not self.paths.openrct2_bin.is_file():
            raise RuntimeError(
                "Could not locate headless OpenRCT2 binary (`openrct2-cli` or `OpenRCT2`). "
                "Pass --openrct2-bin or set OPENRCT2_BIN."
            )

        prefix = f"openrct2-headless-{slugify(self.scenario.name)[:24]}-"
        temp_dir = Path(tempfile.mkdtemp(prefix=prefix))
        (temp_dir / "plugin").mkdir(parents=True, exist_ok=True)
        (temp_dir / "save").mkdir(parents=True, exist_ok=True)

        shutil.copy2(self.paths.plugin_bundle, temp_dir / "plugin" / "openrct2-agent-bridge.js")

        plugin_store = {
            "agentBridge": {
                "port": self.port,
                "mode": "enabled",
                "autoFollowCamera": False,
                "allowTimeControl": True,
                "allowRawActions": True,
            }
        }
        (temp_dir / "plugin.store.json").write_text(json.dumps(plugin_store, indent=2), encoding="utf-8")

        config_lines = [
            "[general]",
            "play_intro = false",
            "autosave = 0",
            "debugging_tools = true",
            f"allow_early_completion = {'true' if self.allow_early_completion else 'false'}",
        ]
        if self.paths.rct2_data_path:
            config_lines.append(f"game_path = {_ini_quote(str(self.paths.rct2_data_path))}")
        if self.paths.rct1_data_path:
            config_lines.append(f"rct1_path = {_ini_quote(str(self.paths.rct1_data_path))}")
        (temp_dir / "config.ini").write_text("\n".join(config_lines) + "\n", encoding="utf-8")

        self.temp_dir = temp_dir
        return temp_dir

    def start(self, startup_timeout: float = 30.0) -> dict[str, Any]:
        """Launch headless OpenRCT2 with the scenario and wait until the bridge reports game_mode == 'normal'."""
        temp_dir = self._prepare_temp_user_dir()
        assert self.paths.openrct2_bin is not None

        cmd = [
            str(self.paths.openrct2_bin),
            str(self.scenario.path),
            "--headless",
            f"--user-data-path={temp_dir}",
        ]
        if self.paths.openrct2_data_path:
            cmd.append(f"--openrct2-data-path={self.paths.openrct2_data_path}")
        if self.paths.rct2_data_path:
            cmd.append(f"--rct2-data-path={self.paths.rct2_data_path}")
        if self.paths.rct1_data_path:
            cmd.append(f"--rct1-data-path={self.paths.rct1_data_path}")

        log_path = self.log_file or (temp_dir / "openrct2-headless.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_handle = open(log_path, "wb")  # noqa: SIM115 - kept open for child process lifetime, closed in stop()

        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
        )

        client = OpenRCT2Client(host=self.host, port=self.port, user_data_path=str(temp_dir))
        deadline = time.monotonic() + startup_timeout
        last_err: Exception | None = None
        try:
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    tail = self._read_log_tail(log_path)
                    raise RuntimeError(
                        f"Headless OpenRCT2 exited early with code {self.proc.returncode} while loading "
                        f"'{self.scenario.name}' ({self.scenario.path}).\nLog tail:\n{tail}"
                    )
                try:
                    status = client.call_raw("get_game_status", timeout=2.0)
                    if status.get("game_mode") == "normal":
                        if self.initial_speed != 1:
                            with contextlib.suppress(Exception):
                                client.call_raw("set_speed", {"speed": self.initial_speed}, timeout=3.0)
                        return status
                except (ConnectionError, OSError, OpenRCT2RpcError) as exc:
                    last_err = exc
                    client.close()
                time.sleep(0.25)

            tail = self._read_log_tail(log_path)
            raise TimeoutError(
                f"Timed out after {startup_timeout:.0f}s waiting for headless OpenRCT2 on "
                f"{self.host}:{self.port} ({last_err}).\nLog tail:\n{tail}"
            )
        except Exception:
            self.stop()
            raise
        finally:
            client.close()

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def export_save(self, client: OpenRCT2Client, save_dir: Path, filename_stem: str) -> Path | None:
        """Save the current park inside OpenRCT2 and copy the resulting `.park` file to `save_dir`."""
        if not self.temp_dir or not self.is_alive():
            return None
        safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", filename_stem).strip("_") or "headless-result"
        try:
            client.call_raw("save_game", {"filename": safe_stem}, timeout=10.0)
        except Exception:
            return None

        src_save = self.temp_dir / "save" / f"{safe_stem}.park"
        # OpenRCT2 writes synchronously, but wait briefly just in case filesystem flush lags
        for _ in range(10):
            if src_save.is_file() and src_save.stat().st_size > 0:
                break
            time.sleep(0.1)
        if not src_save.is_file():
            return None

        save_dir.mkdir(parents=True, exist_ok=True)
        dest_save = save_dir / f"{safe_stem}.park"
        shutil.copy2(src_save, dest_save)
        return dest_save

    def stop(self) -> None:
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        self.proc.wait(timeout=2.0)
            self.proc = None

        if self._log_handle is not None:
            with contextlib.suppress(OSError):
                self._log_handle.close()
            self._log_handle = None

        if self.temp_dir is not None and not self.keep_temp_dir:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
            self.temp_dir = None

    @staticmethod
    def _read_log_tail(log_path: Path, max_chars: int = 1200) -> str:
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
            return text[-max_chars:]
        except OSError:
            return ""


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
        client: OpenRCT2Client,
        session: HeadlessOpenRCT2Session,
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
