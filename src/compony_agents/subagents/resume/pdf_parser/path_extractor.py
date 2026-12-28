from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal
from urllib.parse import unquote, urlparse

PlatformStyle = Literal["auto", "windows", "posix"]


@dataclass(frozen=True)
class ExtractedPath:
    """提取结果对象，保留原始片段、推断风格与绝对路径。"""

    raw: str
    style: Literal["windows", "posix"]
    absolute_path: str
    is_file_uri: bool = False


class PathExtractor:
    """从文本中提取 Windows / Linux / file:// 路径并转换为绝对路径。"""

    # 1. file:// URI（支持单/双/三斜杠及带引号形式）
    _FILE_URI_RE = re.compile(
        r"""file:///[^\s"'<>|*?]+|file://[^\s"'<>|*?]+""",
        re.IGNORECASE,
    )

    # 2. 带引号的路径（优先匹配，支持含空格、括号、中文、file:// 等）
    _QUOTED_PATH_RE = re.compile(
        r"""(?P<quote>["'])"""
        r"""(?P<path>file://.+?|(?:[A-Za-z]:[\\/]|\\\\|~/|\.{1,2}[\\/]|/(?!/)).+?)"""
        r"""(?P=quote)""",
        re.IGNORECASE,
    )

    # 3. Windows 路径：盘符路径（C:\... 或 C:/...）或 UNC 路径（\\server\share\...）
    _WIN_PATH_RE = re.compile(
        r"""(?:"""
        r"""\\\\[A-Za-z0-9._$-]+\\[^\s"'<>|*?]+"""  # UNC
        r"""|"""
        r"""[A-Za-z]:(?:[\\/][^\s"'<>|*?]+)+[\\/]?"""  # C:\a\b 或 C:/a/b
        r""")""",
    )

    # 4. POSIX/Linux 路径：~/...、./...、../... 或 /a/b（排除 // 协议头与纯 URL）
    _POSIX_PATH_RE = re.compile(
        r"""(?:(?<![A-Za-z0-9_.-]))"""
        r"""(?:"""
        r"""~(?:/[^\s"'<>|*?]+)+"""  # ~/a/b
        r"""|\.{1,2}/[^\s"'<>|*?]+"""  # ./a/b 或 ../a/b
        r"""|/(?!/)(?:[^\s"'<>|*?/:]+/)*[^\s"'<>|*?]+"""  # /a/b/c
        r""")""",
    )

    _TRAILING_PUNCT_RE = re.compile(r"""[,;!?。，；：！？】」』》)>]+$""")

    def __init__(
        self,
        *,
        base_dir: str | Path | None = None,
        style: PlatformStyle = "auto",
        strict_os_resolve: bool = False,
        deduplicate: bool = True,
    ) -> None:
        self.base_dir = Path(base_dir).resolve() if base_dir is not None else None
        self.style: PlatformStyle = style
        self.strict_os_resolve = strict_os_resolve
        self.deduplicate = deduplicate

    @staticmethod
    def is_file_uri(value: str) -> bool:
        return value.strip().lower().startswith("file://")

    @classmethod
    def parse_file_uri(cls, uri: str) -> tuple[str, Literal["windows", "posix"]]:
        """
        解析 file:// URI 为本地路径字符串及平台风格。

        支持：
        - file:///etc/nginx/nginx.conf -> (/etc/nginx/nginx.conf, "posix")
        - file://localhost/etc/nginx/nginx.conf -> (/etc/nginx/nginx.conf, "posix")
        - file:///C:/Users/Alice/a%20b.txt -> (C:/Users/Alice/a b.txt, "windows")
        - file://server/share/doc.pdf -> (\\\\server\\share\\doc.pdf, "windows")
        """
        parsed = urlparse(uri.strip())
        if parsed.scheme.lower() != "file":
            raise ValueError(f"Not a file:// URI: {uri}")

        host = (parsed.netloc or "").strip()
        path = unquote(parsed.path or "")

        # Windows 盘符形式：/C:/foo 或 /C:\foo
        if re.match(r"^/[A-Za-z]:[\\/]", path):
            win_path = path.lstrip("/").replace("/", "\\")
            return win_path, "windows"

        # Windows UNC 形式：file://server/share/path
        if host and host.lower() != "localhost":
            unc = f"\\\\{host}{path.replace('/', '\\')}"
            return unc, "windows"

        # POSIX / localhost 形式
        posix_path = path if path.startswith("/") else f"/{path}"
        return posix_path, "posix"

    def detect_style(self, raw: str) -> Literal["windows", "posix"]:
        if self.is_file_uri(raw):
            _, uri_style = self.parse_file_uri(raw)
            return uri_style
        if re.match(r"^[A-Za-z]:[\\/]", raw) or raw.startswith("\\\\"):
            return "windows"
        if "\\" in raw and "/" not in raw:
            return "windows"
        return "posix"

    def _expand_env_vars(self, path_str: str, style: Literal["windows", "posix"]) -> str:
        expanded = os.path.expandvars(path_str)

        def _replace_win_env(match: re.Match[str]) -> str:
            key = match.group(1)
            return os.environ.get(key, match.group(0))

        expanded = re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%", _replace_win_env, expanded)

        def _replace_posix_env(match: re.Match[str]) -> str:
            key = match.group(1) or match.group(2)
            return os.environ.get(key, match.group(0))

        if style == "posix" or os.name != "nt":
            expanded = re.sub(
                r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)",
                _replace_posix_env,
                expanded,
            )
        return expanded

    @classmethod
    def _clean_candidate(cls, candidate: str) -> str:
        cleaned = candidate.strip()
        while cleaned and cls._TRAILING_PUNCT_RE.search(cleaned):
            if cleaned.endswith(")") and cleaned.count("(") >= cleaned.count(")"):
                break
            cleaned = cls._TRAILING_PUNCT_RE.sub("", cleaned)
        return cleaned

    def to_absolute_path(
        self,
        raw_path: str,
        *,
        base_dir: str | Path | None = None,
        style: PlatformStyle | None = None,
        strict_os_resolve: bool | None = None,
    ) -> ExtractedPath:
        cleaned_raw = self._clean_candidate(raw_path)
        file_uri = self.is_file_uri(cleaned_raw)

        if file_uri:
            working_path, uri_style = self.parse_file_uri(cleaned_raw)
            resolved_style: Literal["windows", "posix"] = (
                uri_style if (style or self.style) == "auto" else (style or self.style)  # type: ignore[assignment]
            )
        else:
            working_path = cleaned_raw
            effective_style = style or self.style
            resolved_style = (
                self.detect_style(working_path)
                if effective_style == "auto"
                else effective_style
            )

        effective_base = (
            Path(base_dir).resolve()
            if base_dir is not None
            else (self.base_dir or Path.cwd().resolve())
        )
        effective_resolve = (
            self.strict_os_resolve if strict_os_resolve is None else strict_os_resolve
        )

        expanded = self._expand_env_vars(working_path, resolved_style)

        if expanded == "~" or expanded.startswith(("~/", "~\\")):
            home = Path.home()
            rest = expanded[1:].lstrip("/\\")
            expanded = str(home / rest) if rest else str(home)

        if resolved_style == "windows":
            win_path = PureWindowsPath(expanded.replace("/", "\\"))
            if win_path.is_absolute() or str(win_path).startswith("\\\\"):
                norm = os.path.normpath(str(win_path))
            else:
                norm = os.path.normpath(str(PureWindowsPath(str(effective_base)) / win_path))

            if effective_resolve and os.name == "nt":
                norm = str(Path(norm).resolve())
        else:
            posix_path = PurePosixPath(expanded.replace("\\", "/"))
            if posix_path.is_absolute():
                norm = os.path.normpath(str(posix_path))
            else:
                base_posix = PurePosixPath(effective_base.as_posix())
                norm = os.path.normpath(str(base_posix / posix_path))

            if effective_resolve and os.name != "nt":
                norm = str(Path(norm).resolve())

        return ExtractedPath(
            raw=cleaned_raw,
            style=resolved_style,
            absolute_path=norm,
            is_file_uri=file_uri,
        )

    def extract_details(self, text: str) -> list[ExtractedPath]:
        """提取路径并返回包含风格、是否 file:// URI 等信息的完整对象列表。"""
        candidates: list[tuple[int, int, str]] = []
        occupied_spans: list[tuple[int, int]] = []

        def _overlaps(start: int, end: int) -> bool:
            return any(not (end <= s or start >= e) for s, e in occupied_spans)

        # 1. 带引号路径（含带空格的 file:// 或本地路径）
        for m in self._QUOTED_PATH_RE.finditer(text):
            start, end = m.span()
            raw = self._clean_candidate(m.group("path"))
            if raw:
                candidates.append((start, end, raw))
                occupied_spans.append((start, end))

        # 2. 未加引号的 file:// URI
        for m in self._FILE_URI_RE.finditer(text):
            start, end = m.span()
            if _overlaps(start, end):
                continue
            raw = self._clean_candidate(m.group(0))
            if raw:
                candidates.append((start, end, raw))
                occupied_spans.append((start, end))

        # 3. 未加引号的 Windows 与 POSIX 路径
        for pattern in (self._WIN_PATH_RE, self._POSIX_PATH_RE):
            for m in pattern.finditer(text):
                start, end = m.span()
                if _overlaps(start, end):
                    continue
                prefix = text[max(0, start - 10) : start]
                if prefix.endswith("://"):
                    continue
                raw = self._clean_candidate(m.group(0))
                if raw:
                    candidates.append((start, end, raw))
                    occupied_spans.append((start, end))

        candidates.sort(key=lambda item: item[0])

        results: list[ExtractedPath] = []
        seen: set[str] = set()

        for _, _, raw in candidates:
            item = self.to_absolute_path(raw)
            if self.deduplicate:
                key = f"{item.style}:{item.absolute_path}"
                if key in seen:
                    continue
                seen.add(key)
            results.append(item)

        return results

    def extract(self, text: str) -> list[str]:
        """提取路径并仅返回绝对路径字符串列表。"""
        return [item.absolute_path for item in self.extract_details(text)]
