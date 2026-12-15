"""嘉立创 EDA 专业版 / EasyEDA Pro CLI 桥接封装。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class EdaCliError(RuntimeError):
    """CLI 调用或返回结果失败时抛出的异常。"""


def find_eda_executable() -> Path:
    """按环境变量、PATH、注册表及常见目录自动定位 `lceda-pro` / `easyeda-pro`。"""
    env_path = os.environ.get("EASYEDA_CLI")
    if env_path:
        p = Path(env_path)
        if p.is_file():
            return p

    for cmd in ("lceda-pro", "easyeda-pro", "lceda-pro.exe", "easyeda-pro.exe"):
        found = shutil.which(cmd)
        if found:
            return Path(found)

    if os.name == "nt":
        reg_candidates = _find_from_windows_registry()
        for p in reg_candidates:
            if p.is_file():
                return p

        common_paths = [
            Path("D:/lceda-pro/lceda-pro.exe"),
            Path("C:/Program Files/lceda-pro/lceda-pro.exe"),
            Path("C:/Program Files/easyeda-pro/easyeda-pro.exe"),
            Path("D:/easyeda-pro/easyeda-pro.exe"),
        ]
        for p in common_paths:
            if p.is_file():
                return p

    raise FileNotFoundError(
        "未找到嘉立创 EDA 专业版可执行文件，请安装 v4.1.70+ 客户端或设置 EASYEDA_CLI 环境变量。"
    )


def _find_from_windows_registry() -> list[Path]:
    import winreg  # 仅在 Windows 下可用

    results: list[Path] = []
    subkeys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for root, subkey_path in subkeys:
        try:
            with winreg.OpenKey(root, subkey_path) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name) as item:
                            display_name, _ = winreg.QueryValueEx(item, "DisplayName")
                            if any(k in str(display_name) for k in ("嘉立创EDA(专业版)", "LCEDA Pro", "EasyEDA Pro")):
                                loc, _ = winreg.QueryValueEx(item, "InstallLocation")
                                loc_path = Path(str(loc))
                                for exe_name in ("lceda-pro.exe", "easyeda-pro.exe"):
                                    results.append(loc_path / exe_name)
                    except OSError:
                        continue
        except OSError:
            continue
    return results


def _extract_json_envelope(stdout: str) -> dict[str, Any]:
    text = (stdout or "").strip()
    if not text:
        raise EdaCliError("CLI 未返回任何输出。")
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                continue
    return json.loads(text)


class EdaCliBridge:
    """嘉立创 EDA 桌面端 CLI 通信桥。"""

    def __init__(self, executable: Path | None = None) -> None:
        self.executable = Path(executable) if executable else find_eda_executable()

    def run_cli(self, args: list[str], timeout: int = 90) -> dict[str, Any]:
        """执行 CLI 命令并解析统一 JSON envelope。"""
        cmd = [str(self.executable), *args]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        if not stdout:
            raise EdaCliError(f"CLI 命令无输出 (exit={proc.returncode}): {' '.join(args)} | stderr={stderr}")
        envelope = _extract_json_envelope(stdout)
        return envelope

    def doctor(self) -> dict[str, Any]:
        """探测运行中编辑器的本地桥接状态。"""
        return self.run_cli(["doctor"], timeout=20)

    def format_validate(self, file_path: Path) -> dict[str, Any]:
        """校验 `.esch2` / `.epcb2` 源码格式。"""
        return self.run_cli(["format", "validate", "--file", file_path.resolve().as_posix()], timeout=30)

    def open_project(self, eprj3_path: Path, headless: bool = False) -> str:
        """打开 `.eprj3` 工程并返回 `sessionId`。"""
        args = ["open", "--path", eprj3_path.resolve().as_posix()]
        if headless:
            args.extend(["--headless", "true"])
        res = self.run_cli(args, timeout=60)
        if not res.get("ok"):
            raise EdaCliError(f"打开工程失败: {res.get('error')}")
        return str(res["value"]["sessionId"])

    def list_sessions(self) -> list[dict[str, Any]]:
        """列出当前运行的全部编辑器会话。"""
        res = self.run_cli(["session", "list"], timeout=20)
        if not res.get("ok"):
            return []
        val = res.get("value")
        return val if isinstance(val, list) else []

    def close_session(self, session_id: str, destroy: bool = True) -> dict[str, Any]:
        """关闭由 CLI 创建的编辑器会话。"""
        args = ["session", "close", "--session", session_id]
        if destroy:
            args.append("--destroy")
        return self.run_cli(args, timeout=30)

    def invoke_js(self, session_id: str, js_code: str, timeout_ms: int = 60000) -> dict[str, Any]:
        """通过临时 `--code-file` 在指定会话中执行扩展 API 脚本。"""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".js", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(js_code)
            tmp_path = Path(tmp.name)

        try:
            cli_timeout = max(30, int(timeout_ms / 1000) + 15)
            res = self.run_cli(
                [
                    "invoke",
                    "--session",
                    session_id,
                    "--code-file",
                    tmp_path.as_posix(),
                    "--timeout",
                    str(timeout_ms),
                ],
                timeout=cli_timeout,
            )
            if not res.get("ok"):
                raise EdaCliError(f"invoke 执行失败: {res.get('error')}")
            return res
        finally:
            tmp_path.unlink(missing_ok=True)


def get_app_project_dirs() -> list[Path]:
    """读取本机嘉立创 EDA / EasyEDA Pro 配置的工程根目录 (`APP_PROJECT_DIR`)。"""
    docs = Path.home() / "Documents"
    candidates = [
        docs / "LCEDA-Pro" / "config.json",
        docs / "EasyEDA-Pro" / "config.json",
    ]
    dirs: list[Path] = []
    for cfg in candidates:
        if cfg.is_file():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8"))
                for raw in data.get("APP_PROJECT_DIR") or []:
                    p = Path(str(raw))
                    if p.exists():
                        dirs.append(p.resolve())
            except (OSError, json.JSONDecodeError):
                continue
        default_proj = cfg.parent / "projects"
        if default_proj.exists():
            dirs.append(default_proj.resolve())
    return dirs


def _is_project_open_in_sessions(
    resolved_eprj3: Path, bridge: EdaCliBridge | None
) -> bool:
    """判断目标工程是否已在活跃的编辑器会话中打开（避免二次 open 落到空白页）。"""
    if bridge is None:
        return False
    try:
        sessions = bridge.list_sessions()
    except Exception:
        return False
    if not isinstance(sessions, list):
        return False
    target_posix = resolved_eprj3.as_posix().lower()
    stem = resolved_eprj3.stem
    for sess in sessions:
        if not isinstance(sess, dict) or sess.get("status") != "alive":
            continue
        spath = str(sess.get("path") or "").replace("\\", "/").lower()
        stitle = str(sess.get("title") or "")
        if spath == target_posix or (stem and stem in stitle):
            return True
    return False


@contextmanager
def staged_project_context(
    eprj3_path: Path, bridge: EdaCliBridge | None = None
) -> Iterator[Path]:
    """若工程位于 `APP_PROJECT_DIR` 之外、目录名不匹配或已在 GUI 打开，则自动暂存到受支持的工程目录下供 CLI 打开。"""
    resolved = eprj3_path.resolve()
    proj_dir = resolved.parent
    app_dirs = get_app_project_dirs()

    in_app_dir = any(
        resolved.is_relative_to(root) for root in app_dirs
    )
    name_matches = proj_dir.name == resolved.stem
    already_open = _is_project_open_in_sessions(resolved, bridge)

    if in_app_dir and name_matches and not already_open:
        yield resolved
        return

    if not app_dirs:
        yield resolved
        return

    stage_parent = app_dirs[0] / f"_sch_doctor_stage_{uuid.uuid4().hex[:8]}"
    staged_dir = stage_parent / resolved.stem
    try:
        stage_parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(proj_dir, staged_dir)
        yield staged_dir / resolved.name
    finally:
        time.sleep(0.4)
        shutil.rmtree(stage_parent, ignore_errors=True)
