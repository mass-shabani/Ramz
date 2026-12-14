"""
Content injection registry for Ramz template_service.

Phase 80.3 — hardened content injection core.

This module provides a named content registry that can later be used by:
- Jinja templates through template_service globals.
- Python-side HTML/string builders.
- Future placeholder substitution and asset bundling helpers.

Current supported source kinds:
- inline: literal content registered by trusted module code.
- file: whole text file loaded from disk.
- fragment: literal region between two markers inside a text file.
- data_uri: file bytes encoded as a base64 data URI.

Future phases may add callable, template, bundle and sprite
helpers without changing the public registration shape.

Important output contract:
`get()` returns HTML-insertion-ready output. For Jinja integration, wrap the
result with Markup or use `get_markup()` to avoid double escaping.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from markupsafe import Markup, escape


KIND_INLINE = "inline"
KIND_FILE = "file"
KIND_FRAGMENT = "fragment"
KIND_DATA_URI = "data_uri"

OUTPUT_MARKUP = "markup"
OUTPUT_TEXT = "text"
OUTPUT_ATTR = "attr"
OUTPUT_JSON = "json"
OUTPUT_URL = "url"

CACHE_PERMANENT = "permanent"
CACHE_MTIME = "mtime"
CACHE_NONE = "none"


SUPPORTED_KINDS = {
    KIND_INLINE,
    KIND_FILE,
    KIND_FRAGMENT,
    KIND_DATA_URI,
}

SUPPORTED_OUTPUTS = {
    OUTPUT_MARKUP,
    OUTPUT_TEXT,
    OUTPUT_ATTR,
    OUTPUT_JSON,
    OUTPUT_URL,
}

SUPPORTED_CACHES = {
    CACHE_PERMANENT,
    CACHE_MTIME,
    CACHE_NONE,
}


@dataclass
class InjectionItem:
    """Registered injectable content item."""

    key: str
    kind: str
    output: str
    cache: str
    content: Any = None
    path: Path | None = None
    module_name: str | None = None
    tags: tuple[str, ...] = ()
    form_id: str | None = None
    fallback: str = ""
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class CacheEntry:
    """Cached raw resolved content."""

    raw: Any
    mtime_ns: int | None = None
    size: int | None = None
    resolved_at: float = field(default_factory=time.time)


class InjectionRegistry:
    """
    Named content registry for server-side injection.

    The registry is intentionally synchronous. Async providers, TTL and
    user-scoped caching, and placeholder substitution are added in later
    Phase 80 tasks.
    """

    def __init__(
        self,
        logger: Any = None,
        allowed_roots: Iterable[str | Path] | None = None,
    ) -> None:
        self._logger = logger
        self._items: dict[str, InjectionItem] = {}
        self._cache: dict[str, CacheEntry] = {}
        self._missing_logged: set[str] = set()
        self._lock = threading.RLock()
        raw_roots = allowed_roots
        if isinstance(raw_roots, (str, Path)):
            raw_roots = (raw_roots,)
        roots: list[Path] = []
        for root in (raw_roots or ()):
            try:
                roots.append(Path(root).expanduser().resolve())
            except Exception:
                self._log("warning", "Injection allowed_root ignored: %r", root)
        self._allowed_roots: tuple[Path, ...] = tuple(roots)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(
        self,
        key: str,
        kind: str,
        *,
        content: Any = None,
        path: str | Path | None = None,
        output: str | None = None,
        cache: str | None = None,
        module_name: str | None = None,
        tags: Iterable[str] = (),
        form_id: str | None = None,
        fallback: str = "",
        **options: Any,
    ) -> InjectionRegistry:
        """
        Register an injectable content item.

        Args:
            key: Dot-namespaced injection key, e.g. "icon.coins".
            kind: Source kind. Currently "inline" or "file".
            content: Literal content for inline items.
            path: File path for file items. Absolute paths are recommended.
            output: Output mode: markup, text, attr, json, url.
            cache: Cache policy. Defaults to permanent for inline and mtime for file.
            module_name: Owning module name, used for cleanup/debugging.
            tags: Optional tags for grouping/filtering.
            form_id: Optional future access-control hook. Unused in MVP.
            fallback: Render-ready fallback raw value on resolve failure.
            **options: Extra provider options reserved for future kinds.

        Returns:
            self, to allow fluent registration.
        """
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Injection key must be a non-empty string.")

        key = key.strip()

        if kind not in SUPPORTED_KINDS:
            raise ValueError(
                f"Unsupported injection kind '{kind}' for key '{key}'. "
                f"Supported kinds: {sorted(SUPPORTED_KINDS)}"
            )

        if output is None:
            output = OUTPUT_URL if kind == KIND_DATA_URI else OUTPUT_MARKUP

        if output not in SUPPORTED_OUTPUTS:
            raise ValueError(
                f"Unsupported injection output '{output}' for key '{key}'. "
                f"Supported outputs: {sorted(SUPPORTED_OUTPUTS)}"
            )

        if cache is None:
            cache = CACHE_PERMANENT if kind == KIND_INLINE else CACHE_MTIME

        if cache not in SUPPORTED_CACHES:
            raise ValueError(
                f"Unsupported injection cache '{cache}' for key '{key}'. "
                f"Supported caches: {sorted(SUPPORTED_CACHES)}"
            )

        if cache == CACHE_MTIME and kind not in (KIND_FILE, KIND_FRAGMENT, KIND_DATA_URI):
            raise ValueError("Cache policy 'mtime' is only valid for file-based items.")

        normalized_tags: tuple[str, ...]
        if tags is None:
            normalized_tags = ()
        elif isinstance(tags, str):
            normalized_tags = (tags,)
        else:
            normalized_tags = tuple(str(tag) for tag in tags)

        resolved_path: Path | None = None

        if kind == KIND_INLINE:
            if content is None:
                raise ValueError(f"Inline injection '{key}' requires content.")

        elif kind in (KIND_FILE, KIND_FRAGMENT, KIND_DATA_URI):
            if path is None:
                raise ValueError(f"File injection '{key}' requires path.")

            resolved_path = Path(path).expanduser().resolve()

            if not resolved_path.exists():
                self._log(
                    "warning",
                    "Injection file does not exist yet: key=%s path=%s",
                    key,
                    resolved_path,
                )

        if kind == KIND_FRAGMENT:
            start_marker = options.get("start")
            end_marker = options.get("end")
            if not isinstance(start_marker, str) or not start_marker:
                raise ValueError(f"Fragment injection '{key}' requires a non-empty 'start' marker.")
            if not isinstance(end_marker, str) or not end_marker:
                raise ValueError(f"Fragment injection '{key}' requires a non-empty 'end' marker.")

        if kind == KIND_DATA_URI:
            mime = options.get("mime")
            if mime is not None:
                if not isinstance(mime, str) or not re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", mime.strip()):
                    raise ValueError(f"Data URI injection '{key}' mime must be a valid type/subtype token.")
                options["mime"] = mime.strip()

        if resolved_path is not None and not self._is_path_allowed(resolved_path):
            raise ValueError(
                f"Injection path for '{key}' is outside the allowed roots: "
                f"{resolved_path}"
            )

        item = InjectionItem(
            key=key,
            kind=kind,
            output=output,
            cache=cache,
            content=content,
            path=resolved_path,
            module_name=module_name,
            tags=normalized_tags,
            form_id=form_id,
            fallback=fallback,
            options=dict(options),
        )

        with self._lock:
            previous = self._items.get(key)

            if previous is not None:
                self._log(
                    "debug",
                    "Injection key replaced: key=%s previous_module=%s new_module=%s",
                    key,
                    previous.module_name,
                    module_name,
                )

            self._items[key] = item
            self._cache.pop(key, None)
            self._missing_logged.discard(key)

        return self

    def unregister(self, key: str) -> bool:
        """Remove a registered item and its cache entry."""
        with self._lock:
            existed = key in self._items
            self._items.pop(key, None)
            self._cache.pop(key, None)
            self._missing_logged.discard(key)
            return existed

    def clear_module(self, module_name: str) -> int:
        """Remove all items owned by a module. Useful during module stop/reload."""
        removed = 0

        with self._lock:
            for key in list(self._items.keys()):
                item = self._items[key]

                if item.module_name == module_name:
                    self._items.pop(key, None)
                    self._cache.pop(key, None)
                    self._missing_logged.discard(key)
                    removed += 1

        return removed

    # ------------------------------------------------------------------
    # Lookup / resolution
    # ------------------------------------------------------------------

    def has(self, key: str) -> bool:
        """Return True if an injection key is registered."""
        with self._lock:
            return key in self._items

    def keys(self) -> list[str]:
        """Return sorted registered keys."""
        with self._lock:
            return sorted(self._items.keys())

    def get(self, key: str, **params: Any) -> str | Markup:
        """
        Resolve an injection key and return HTML-insertion-ready output.

        Unknown keys fail soft: return empty string and log once.
        Provider errors fail soft: return cached value if available, otherwise
        the registered fallback.

        Params are accepted for API compatibility with future dynamic providers.
        Inline/file providers currently ignore params.
        """
        with self._lock:
            item = self._items.get(key)

            if item is None:
                if key not in self._missing_logged:
                    self._missing_logged.add(key)
                    self._log("warning", "Injection key not registered: %s", key)

                return ""

            try:
                raw = self._resolve_raw_locked(item)
                return self._format_output(item, raw)

            except Exception as exc:
                self._log(
                    "warning",
                    "Injection resolve failed: key=%s error=%s",
                    key,
                    exc,
                )

                entry = self._cache.get(key)

                if entry is not None:
                    return self._format_output(item, entry.raw)

                return self._format_fallback(item)

    def get_markup(self, key: str, **params: Any) -> Markup:
        """
        Resolve an injection key and mark the final output as safe for Jinja.

        This is the recommended helper for Jinja globals because `get()` already
        applies the selected output escaping/encoding.
        """
        return Markup(self.get(key, **params))

    def url(self, key: str, **params: Any) -> str:
        """
        Resolve an injection key and return the RAW string value.

        Intended for URL-ish payloads (data URIs, asset URLs) that must be
        usable outside HTML — e.g. in JSON responses or Python string
        building. No HTML escaping is applied here.

        Unknown keys and provider errors fail soft exactly like `get()`.
        """
        with self._lock:
            item = self._items.get(key)

            if item is None:
                if key not in self._missing_logged:
                    self._missing_logged.add(key)
                    self._log("warning", "Injection key not registered: %s", key)

                return ""

            try:
                raw = self._resolve_raw_locked(item)
                return "" if raw is None else str(raw)

            except Exception as exc:
                self._log(
                    "warning",
                    "Injection url resolve failed: key=%s error=%s",
                    key,
                    exc,
                )

                entry = self._cache.get(key)

                if entry is not None:
                    return "" if entry.raw is None else str(entry.raw)

                return self._fallback_raw(item)

    def url_markup(self, key: str, **params: Any) -> Markup:
        """
        Resolve an injection key as an attribute-safe, Jinja-safe URL.

        The raw value is HTML-escaped and then marked safe, so Jinja's
        autoescape does not escape it a second time.
        """
        return Markup(escape(self.url(key, **params)))

    def info(self) -> dict[str, dict[str, Any]]:
        """Return registry metadata without exposing raw content."""
        with self._lock:
            result: dict[str, dict[str, Any]] = {}

            for key in sorted(self._items.keys()):
                item = self._items[key]
                entry = self._cache.get(key)

                result[key] = {
                    "kind": item.kind,
                    "output": item.output,
                    "cache": item.cache,
                    "module_name": item.module_name,
                    "tags": list(item.tags),
                    "form_id": item.form_id,
                    "path": str(item.path) if item.path is not None else None,
                    "cached": entry is not None,
                    "resolved_at": entry.resolved_at if entry is not None else None,
                    "options": dict(item.options),
                }

            return result

    def __contains__(self, key: str) -> bool:
        return self.has(key)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    # ------------------------------------------------------------------
    # Internal resolution
    # ------------------------------------------------------------------

    def _resolve_raw_locked(self, item: InjectionItem) -> Any:
        """Resolve raw content. Caller must hold self._lock."""
        if item.cache == CACHE_NONE:
            return self._read_source_locked(item)

        entry = self._cache.get(item.key)

        if item.cache == CACHE_PERMANENT:
            if entry is not None:
                return entry.raw

            raw = self._read_source_locked(item)
            self._cache[item.key] = CacheEntry(raw=raw)
            return raw

        if item.cache == CACHE_MTIME:
            stat = self._stat_file_locked(item)

            if (
                entry is not None
                and entry.mtime_ns == stat.st_mtime_ns
                and entry.size == stat.st_size
            ):
                return entry.raw

            raw = self._read_source_locked(item)

            self._cache[item.key] = CacheEntry(
                raw=raw,
                mtime_ns=stat.st_mtime_ns,
                size=stat.st_size,
            )

            return raw

        return self._read_source_locked(item)

    def _read_source_locked(self, item: InjectionItem) -> Any:
        """Read raw content from the registered source."""
        if item.kind == KIND_INLINE:
            return item.content

        if item.kind in (KIND_FILE, KIND_FRAGMENT, KIND_DATA_URI):
            if item.path is None:
                raise ValueError(f"File injection '{item.key}' has no path.")

            resolved = item.path.resolve()
            if not self._is_path_allowed(resolved):
                raise ValueError(f"Injection path escaped allowed roots at read time: {resolved}")

            if item.kind == KIND_DATA_URI:
                return self._read_data_uri_locked(item)

            encoding = str(item.options.get("encoding", "utf-8"))
            text = item.path.read_text(encoding=encoding)

            if item.kind == KIND_FRAGMENT:
                return self._extract_fragment(text, item)

            return text

        raise ValueError(f"Unsupported injection kind: {item.kind}")

    def _extract_fragment(self, text: str, item: InjectionItem) -> str:
        """Extract literal text between start/end markers."""
        start = item.options.get("start")
        end = item.options.get("end")

        if not isinstance(start, str) or not start:
            raise ValueError(f"Fragment injection '{item.key}' has invalid 'start' marker.")
        if not isinstance(end, str) or not end:
            raise ValueError(f"Fragment injection '{item.key}' has invalid 'end' marker.")

        start_index = text.find(start)
        if start_index < 0:
            raise ValueError(f"Fragment start marker not found for '{item.key}'.")

        content_start = start_index + len(start)
        end_index = text.find(end, content_start)
        if end_index < 0:
            raise ValueError(f"Fragment end marker not found for '{item.key}'.")

        return text[content_start:end_index]

    def _read_data_uri_locked(self, item: InjectionItem) -> str:
        """Read a file and return a base64 data URI."""
        if item.path is None:
            raise ValueError(f"Data URI injection '{item.key}' has no path.")

        mime = item.options.get("mime")
        if mime is None:
            guessed, _ = mimetypes.guess_type(str(item.path))
            mime = guessed or "application/octet-stream"

        mime = str(mime)
        data = item.path.read_bytes()
        encoded = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    def _is_path_allowed(self, path: Path) -> bool:
        """
        Return True if `path` is inside one of the configured allowed roots.

        When no roots are configured the registry is unrestricted, which
        keeps standalone/test usage working. Production wiring passes
        allowed_roots so file-based injections cannot escape the app tree.
        """
        if not self._allowed_roots:
            return True

        for root in self._allowed_roots:
            try:
                path.relative_to(root)
                return True
            except ValueError:
                continue

        return False

    def _stat_file_locked(self, item: InjectionItem) -> Any:
        """Stat file for mtime cache validation."""
        if item.path is None:
            raise ValueError(f"File injection '{item.key}' has no path.")

        return item.path.stat()

    # ------------------------------------------------------------------
    # Output formatting
    # ------------------------------------------------------------------

    def _fallback_raw(self, item: InjectionItem) -> str:
        """Return a raw fallback string; JSON fallbacks must be valid JSON."""
        if item.output == OUTPUT_JSON:
            text = item.fallback or "null"
            try:
                json.loads(text)
                return text
            except Exception:
                return json.dumps(item.fallback)
        return str(item.fallback)

    def _format_fallback(self, item: InjectionItem) -> str | Markup:
        """Format fallback according to output mode without breaking JSON."""
        raw = self._fallback_raw(item)
        if item.output == OUTPUT_JSON:
            return "null" if raw == "null" else self._json_dumps_safe(json.loads(raw))
        return self._format_output(item, raw)

    def _format_output(self, item: InjectionItem, raw: Any) -> str | Markup:
        """Format raw content according to the registered output mode."""
        if raw is None:
            raw = ""

        if item.output == OUTPUT_MARKUP:
            return Markup(str(raw))

        if item.output == OUTPUT_TEXT:
            return str(escape(str(raw)))

        if item.output == OUTPUT_ATTR:
            return str(escape(str(raw))).replace("`", "&#96;")

        if item.output == OUTPUT_JSON:
            return self._json_dumps_safe(raw)

        if item.output == OUTPUT_URL:
            return str(escape(str(raw)))

        return str(escape(str(raw)))

    @staticmethod
    def _json_dumps_safe(value: Any) -> str:
        """
        JSON encode for safe embedding in HTML/script contexts.

        Escapes HTML-sensitive characters and JS line separators.
        """
        text = json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )

        return (
            text.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def _log(self, level: str, message: str, *args: Any) -> None:
        """Best-effort logging without depending on a specific logger API."""
        if self._logger is None:
            return

        try:
            text = message % args if args else message
        except Exception:
            text = message

        method = getattr(self._logger, level, None)

        if method is None and level == "warning":
            method = getattr(self._logger, "warn", None)

        if callable(method):
            try:
                method(text)
            except Exception:
                pass


__all__ = [
    "InjectionRegistry",
    "InjectionItem",
    "CacheEntry",
    "KIND_INLINE",
    "KIND_FILE",
    "KIND_FRAGMENT",
    "KIND_DATA_URI",
    "OUTPUT_MARKUP",
    "OUTPUT_TEXT",
    "OUTPUT_ATTR",
    "OUTPUT_JSON",
    "OUTPUT_URL",
    "CACHE_PERMANENT",
    "CACHE_MTIME",
    "CACHE_NONE",
]