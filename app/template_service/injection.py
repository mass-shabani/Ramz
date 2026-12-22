"""
Content injection registry for Ramz template_service.

Phase 80.6 — dynamic injection core.

This module provides a named content registry that can later be used by:
- Jinja templates through template_service globals.
- Python-side HTML/string builders.
- Future placeholder substitution and asset bundling helpers.

Current supported source kinds:
- inline: literal content registered by trusted module code.
- file: whole text file loaded from disk.
- fragment: literal region between two markers inside a text file.
- data_uri: file bytes encoded as a base64 data URI.
- bundle: ordered concatenation of other registered keys.
- callable: value produced by a trusted synchronous provider.

Future phases may add template and sprite helpers without
changing the public registration shape.

Important output contract:
`get()` returns HTML-insertion-ready output. For Jinja integration, wrap the
result with Markup or use `get_markup()` to avoid double escaping.
"""

from __future__ import annotations

import base64
import hashlib
import inspect
import json
import mimetypes
import os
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
KIND_BUNDLE = "bundle"
KIND_CALLABLE = "callable"

OUTPUT_MARKUP = "markup"
OUTPUT_TEXT = "text"
OUTPUT_ATTR = "attr"
OUTPUT_JSON = "json"
OUTPUT_URL = "url"

CACHE_PERMANENT = "permanent"
CACHE_MTIME = "mtime"
CACHE_TTL = "ttl"
CACHE_NONE = "none"


SUPPORTED_KINDS = {
    KIND_INLINE,
    KIND_FILE,
    KIND_FRAGMENT,
    KIND_DATA_URI,
    KIND_BUNDLE,
    KIND_CALLABLE,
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
    CACHE_TTL,
    CACHE_NONE,
}

SCOPE_GLOBAL = "global"
SCOPE_USER = "user"

SUPPORTED_SCOPES = {
    SCOPE_GLOBAL,
    SCOPE_USER,
}

# Option keys masked by info() so introspection cannot leak credentials.
REDACTED_OPTION_KEYS = frozenset({
    "secret",
    "token",
    "password",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "private_key",
})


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
    """Cached raw and preformatted injection values."""

    raw: Any
    value: str | Markup = ""
    markup: Markup = Markup("")
    raw_text: str = ""
    url_markup: Markup = Markup("")
    mtime_ns: int | None = None
    size: int | None = None
    resolved_at: float = field(default_factory=time.time)
    checked_at: float = 0.0
    stale_since: float | None = None
    expires_at: float | None = None


class InjectionRegistry:
    """
    Named content registry for server-side injection.

    Static kinds (inline/file/fragment/data_uri/bundle) resolve synchronously
    and cache preformatted values. Callable providers cache per parameter
    signature; scope="user" requires an explicit user_id and never reads or
    writes the cache without one. TTL entries expire by wall clock. warm(),
    refresh() and invalidate() let startup code or a future worker manage
    cache lifetime. Async providers are resolved only by aget()/awarm(); the
    sync path returns the fallback, so async keys must be warmed at startup.
    """

    def __init__(
        self,
        logger: Any = None,
        allowed_roots: Iterable[str | Path] | None = None,
    ) -> None:
        self._logger = logger
        self._items: dict[str, InjectionItem] = {}
        self._cache: dict[str, CacheEntry] = {}
        self._dyn_cache: dict[str, dict[str, CacheEntry]] = {}
        self._missing_logged: set[str] = set()
        self._error_logged: set[str] = set()
        self._log_cache_max = 512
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
        if not self._allowed_roots:
            self._log(
                "warning",
                "InjectionRegistry has no allowed_roots; file paths are unrestricted.",
            )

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
            kind: Source kind: inline, file, fragment, data_uri, bundle,
                callable.
            content: Literal content for inline items.
            path: File path for file-based items. Absolute paths recommended.
            output: Output mode: markup, text, attr, json, url.
                Defaults to url for data_uri and markup otherwise.
            cache: Cache policy: permanent, mtime, ttl, none. Defaults to
                permanent for inline and mtime for file-based items.
            module_name: Owning module name, used for cleanup/debugging.
            tags: Optional tags for grouping/filtering.
            form_id: Optional future access-control hook. Unused in MVP.
            fallback: Fallback raw value on resolve failure. For json output
                it must be valid JSON; an empty fallback yields null.
            **options: Provider options. Supported:
                encoding (file/fragment), start/end (fragment), mime (data_uri),
                mtime_interval (seconds between mtime checks, default 1.0;
                zero or negative checks on every call),
                stale_ttl (seconds to serve stale cache on error, default 300;
                negative means unlimited),
                ttl (seconds before a 'ttl' entry expires; required when
                cache='ttl', must be greater than zero),
                sources (bundle: ordered key list; every key must resolve),
                separator (bundle: string joined between parts, default ""),
                provider (callable: trusted function returning the raw value;
                it receives the params passed to get()/url() as keyword
                arguments). An async provider is resolved only by aget() or
                awarm(); the sync path returns the fallback and logs once,
                so an async provider must be warmed at startup.
                Params are cached per signature for callable items only.
                Bundle sources are always resolved without params.
                scope (callable: 'global' default, or 'user'). A 'user'
                scoped key requires an explicit user_id param; without it
                nothing is read from or written to the cache and the
                fallback is returned.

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
            cache = (
                CACHE_PERMANENT
                if kind in (KIND_INLINE, KIND_BUNDLE, KIND_CALLABLE)
                else CACHE_MTIME
            )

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

        if kind == KIND_BUNDLE:
            sources = options.get("sources")
            if not isinstance(sources, (list, tuple)) or not sources:
                raise ValueError(
                    f"Bundle injection '{key}' requires a non-empty 'sources' list."
                )
            normalized_sources: list[str] = []
            for src in sources:
                if not isinstance(src, str) or not src.strip():
                    raise ValueError(
                        f"Bundle injection '{key}' sources must be non-empty strings."
                    )
                normalized_sources.append(src.strip())
            if key in normalized_sources:
                raise ValueError(
                    f"Bundle injection '{key}' cannot include itself in sources."
                )
            options["sources"] = tuple(normalized_sources)
            if not isinstance(options.get("separator", ""), str):
                raise ValueError(
                    f"Bundle injection '{key}' separator must be a string."
                )
            if output == OUTPUT_JSON:
                raise ValueError(
                    f"Bundle injection '{key}' does not support json output; "
                    f"use markup, text, attr or url."
                )

        if kind == KIND_CALLABLE:
            provider = options.get("provider")
            if not callable(provider):
                raise ValueError(
                    f"Callable injection '{key}' requires a 'provider' callable."
                )
            options["is_async"] = bool(inspect.iscoroutinefunction(provider))
            scope = options.get("scope", SCOPE_GLOBAL)
            if scope not in SUPPORTED_SCOPES:
                raise ValueError(
                    f"Callable injection '{key}' scope must be one of "
                    f"{sorted(SUPPORTED_SCOPES)}."
                )
            options["scope"] = scope

        for opt_name in ("mtime_interval", "stale_ttl", "ttl"):
            if opt_name in options:
                try:
                    options[opt_name] = float(options[opt_name])
                except (TypeError, ValueError):
                    raise ValueError(
                        f"Injection '{key}' option '{opt_name}' must be a number."
                    ) from None

        if cache == CACHE_TTL:
            if "ttl" not in options:
                raise ValueError(
                    f"Cache policy 'ttl' for '{key}' requires a 'ttl' option "
                    f"in seconds."
                )
            if options["ttl"] <= 0:
                raise ValueError(
                    f"Cache policy 'ttl' for '{key}' requires ttl > 0; "
                    f"use cache='none' to resolve on every call."
                )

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

    def add_root(self, path: str | Path) -> bool:
        """
        Add an allowed root for file-based injections at runtime.

        Massir module groups define their own paths, so modules may live
        anywhere. A module that needs file-based injection registers its
        own directory here instead of relying on a fixed project layout.
        """
        try:
            root = Path(path).expanduser().resolve()
        except Exception:
            self._log("warning", "Injection add_root ignored: %r", path)
            return False

        with self._lock:
            if root in self._allowed_roots:
                return False
            self._allowed_roots = self._allowed_roots + (root,)

        self._log("info", "Injection allowed_root added: %s", root)
        return True

    def unregister(self, key: str) -> bool:
        """Remove a registered item and both of its cache entries."""
        with self._lock:
            existed = key in self._items
            self._items.pop(key, None)
            self._cache.pop(key, None)
            self._dyn_cache.pop(key, None)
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
                    self._dyn_cache.pop(key, None)
                    self._missing_logged.discard(key)
                    removed += 1

        return removed

    # ------------------------------------------------------------------
    # Lookup / resolution
    # ------------------------------------------------------------------

    def has(self, key: str) -> bool:
        """Return True if an injection key is registered."""
        return key in self._items

    def keys(self) -> list[str]:
        """Return sorted registered keys."""
        return sorted(list(self._items))

    def get(self, key: str, **params: Any) -> str | Markup:
        """
        Resolve an injection key and return HTML-insertion-ready output.

        Hot path for permanent cached items is lock-free and returns a
        preformatted value. Unknown keys and provider errors fail soft.
        """
        return self._resolve(key, params, mode="value")

    def get_markup(self, key: str, **params: Any) -> Markup:
        """
        Resolve an injection key as Jinja-safe markup.

        The returned value is preformatted and already marked safe where
        appropriate, so Jinja autoescape does not double-escape it.
        """
        return self._resolve(key, params, mode="markup")

    def url(self, key: str, **params: Any) -> str:
        """
        Resolve an injection key and return the RAW string value.

        Intended for URL-ish payloads usable outside HTML. No HTML escaping
        is applied here. Unknown keys and provider errors fail soft.
        """
        return self._resolve(key, params, mode="raw")

    def url_markup(self, key: str, **params: Any) -> Markup:
        """
        Resolve an injection key as an attribute-safe, Jinja-safe URL.

        The returned value is pre-escaped and marked safe.
        """
        return self._resolve(key, params, mode="url")

    # ------------------------------------------------------------------
    # Cache lifecycle — startup warm-up and future refresh workers
    # ------------------------------------------------------------------

    def _warm_order(self, keys: list[str]) -> list[str]:
        """
        Order warm targets so bundles come last, stably.

        A bundle reads its sources. Warming sources first lets the bundle
        reuse their fresh entries instead of resolving them a second time,
        and avoids a spurious failure when a source is async and has not
        been warmed yet. Registration order is preserved within each group.
        """
        def rank(key: str) -> int:
            item = self._items.get(key)
            return 1 if item is not None and item.kind == KIND_BUNDLE else 0

        return sorted(keys, key=rank)

    def warm(
        self,
        keys: Iterable[str] | None = None,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        """
        Pre-resolve keys so the first request pays no provider cost.

        keys=None warms every registered key. force=True re-resolves even
        when a fresh entry exists. CACHE_NONE keys are skipped because they
        cannot be cached. Never raises: failures are logged and reported.
        """
        targets = self._warm_order(
            list(self._items) if keys is None else list(keys)
        )
        warmed = 0
        skipped: list[str] = []
        failed: list[str] = []
        started = time.time()

        for key in targets:
            item = self._items.get(key)
            if item is None:
                failed.append(key)
                continue
            if item.cache == CACHE_NONE:
                skipped.append(key)
                continue
            if item.kind == KIND_CALLABLE:
                if item.options.get("scope", SCOPE_GLOBAL) == SCOPE_USER:
                    skipped.append(key)
                    continue
                if item.options.get("is_async"):
                    skipped.append(key)
                    continue
                bucket = self._dyn_cache.get(key)
                entry = bucket.get("") if bucket is not None else None
            else:
                entry = self._cache.get(key)
            if not force:
                try:
                    if entry is not None and self._entry_fresh(item, entry):
                        warmed += 1
                        continue
                except Exception:
                    pass
            try:
                new_entry = self._build_entry(item)
            except Exception as exc:
                self._log(
                    "warning",
                    "Injection warm failed: key=%s error=%s",
                    key,
                    exc,
                )
                failed.append(key)
                continue
            with self._lock:
                if item.kind == KIND_CALLABLE:
                    self._dyn_cache.setdefault(key, {})[""] = new_entry
                else:
                    self._cache[key] = new_entry
            self._error_logged.discard(key)
            warmed += 1

        return {
            "requested": len(targets),
            "warmed": warmed,
            "skipped": skipped,
            "failed": failed,
            "elapsed_ms": (time.time() - started) * 1000.0,
        }

    def invalidate(
        self,
        key: str | None = None,
        *,
        module_name: str | None = None,
        tags: Iterable[str] | None = None,
    ) -> int:
        """
        Drop cache entries without unregistering items.

        key selects one entry. module_name and tags select groups and are
        ANDed together. With no selector every entry is dropped. Returns
        the number of entries dropped.
        """
        want_tags = set(tags) if tags is not None else None

        with self._lock:
            if key is not None:
                dropped = 1 if self._cache.pop(key, None) is not None else 0
                if self._dyn_cache.pop(key, None) is not None:
                    dropped += 1
                return dropped

            dropped = 0
            for item_key in list(self._items.keys()):
                item = self._items[item_key]
                if module_name is not None and item.module_name != module_name:
                    continue
                if want_tags is not None and not want_tags.intersection(item.tags):
                    continue
                if self._cache.pop(item_key, None) is not None:
                    dropped += 1
                if self._dyn_cache.pop(item_key, None) is not None:
                    dropped += 1
            return dropped

    def refresh(self, key: str, **params: Any) -> bool:
        """
        Re-resolve one key now and atomically replace its cache entry.

        Readers see either the old or the new entry, never a partial one.
        On provider failure the previous entry is kept so stale serving
        still works. Returns False for unknown keys or failed providers.
        Callable keys accept the same params as get(); a user-scoped key
        needs an explicit user_id so a worker can refresh one user's entry.
        """
        item = self._items.get(key)
        if item is None:
            return False

        sig = ""
        if item.kind == KIND_CALLABLE:
            if item.options.get("is_async"):
                self._log(
                    "warning",
                    "Injection refresh is sync; use awarm([key], force=True): %s",
                    key,
                )
                return False
            if (
                item.options.get("scope", SCOPE_GLOBAL) == SCOPE_USER
                and not params.get("user_id")
            ):
                self._log(
                    "warning",
                    "Injection refresh needs user_id: key=%s",
                    key,
                )
                return False
            computed = self._dyn_sig(params)
            if computed is None:
                return False
            sig = computed

        try:
            new_entry = self._build_entry(
                item, params if item.kind == KIND_CALLABLE else None
            )
        except Exception as exc:
            self._log(
                "warning",
                "Injection refresh failed: key=%s error=%s",
                key,
                exc,
            )
            return False
        if item.cache == CACHE_NONE:
            return True
        with self._lock:
            if item.kind == KIND_CALLABLE:
                self._dyn_cache.setdefault(key, {})[sig] = new_entry
            else:
                self._cache[key] = new_entry
        self._error_logged.discard(key)
        return True

    def cache_info(self) -> dict[str, dict[str, Any]]:
        """
        Cache state per key for operators and future refresh workers.

        No raw content is exposed. age and expires_in are seconds; None
        means not applicable for that policy.
        """
        now = time.time()
        with self._lock:
            result: dict[str, dict[str, Any]] = {}
            for key in sorted(self._items.keys()):
                item = self._items[key]
                if item.kind == KIND_CALLABLE:
                    bucket = self._dyn_cache.get(key)
                    entry = bucket.get("") if bucket is not None else None
                    variants = len(bucket) if bucket is not None else 0
                else:
                    entry = self._cache.get(key)
                    variants = 1 if entry is not None else 0
                result[key] = {
                    "kind": item.kind,
                    "cache": item.cache,
                    "scope": item.options.get("scope", SCOPE_GLOBAL),
                    "is_async": bool(item.options.get("is_async")),
                    "module_name": item.module_name,
                    "tags": list(item.tags),
                    "variants": variants,
                    "cached": entry is not None,
                    "age": (now - entry.resolved_at) if entry is not None else None,
                    "expires_in": (
                        entry.expires_at - now
                        if entry is not None and entry.expires_at is not None
                        else None
                    ),
                    "stale": entry is not None and entry.stale_since is not None,
                    "ttl": item.options.get("ttl"),
                }
            return result

    # ------------------------------------------------------------------
    # Async API — required for async providers, optional for everything else
    # ------------------------------------------------------------------

    async def aget(self, key: str, **params: Any) -> str | Markup:
        """Async counterpart of get(). Awaits async providers."""
        return await self._aresolve(key, params, mode="value")

    async def aget_markup(self, key: str, **params: Any) -> Markup:
        """Async counterpart of get_markup()."""
        return await self._aresolve(key, params, mode="markup")

    async def aurl(self, key: str, **params: Any) -> str:
        """Async counterpart of url(): raw string, no HTML escaping."""
        return await self._aresolve(key, params, mode="raw")

    async def aurl_markup(self, key: str, **params: Any) -> Markup:
        """Async counterpart of url_markup(): escaped, Jinja-safe."""
        return await self._aresolve(key, params, mode="url")

    async def awarm(
        self,
        keys: Iterable[str] | None = None,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        """
        Warm keys, awaiting async providers. Call this at module startup so
        the request path never has to await a provider.

        Sequential by design: a future refresh worker can batch or parallelize
        without changing this contract. CACHE_NONE keys and user-scoped keys
        are skipped because neither can be pre-cached.
        """
        targets = self._warm_order(
            list(self._items) if keys is None else list(keys)
        )
        warmed = 0
        skipped: list[str] = []
        failed: list[str] = []
        started = time.time()

        for key in targets:
            item = self._items.get(key)
            if item is None:
                failed.append(key)
                continue
            if item.cache == CACHE_NONE:
                skipped.append(key)
                continue
            is_callable = item.kind == KIND_CALLABLE
            if is_callable:
                if item.options.get("scope", SCOPE_GLOBAL) == SCOPE_USER:
                    skipped.append(key)
                    continue
                bucket = self._dyn_cache.get(key)
                entry = bucket.get("") if bucket is not None else None
            else:
                entry = self._cache.get(key)
            if not force:
                try:
                    if entry is not None and self._entry_fresh(item, entry):
                        warmed += 1
                        continue
                except Exception:
                    pass
            try:
                if is_callable and item.options.get("is_async"):
                    new_entry = await self._abuild_entry(item, {})
                else:
                    new_entry = self._build_entry(item)
            except Exception as exc:
                self._log(
                    "warning",
                    "Injection awarm failed: key=%s error=%s",
                    key,
                    exc,
                )
                failed.append(key)
                continue
            with self._lock:
                if is_callable:
                    self._dyn_cache.setdefault(key, {})[""] = new_entry
                else:
                    self._cache[key] = new_entry
            self._error_logged.discard(key)
            warmed += 1

        return {
            "requested": len(targets),
            "warmed": warmed,
            "skipped": skipped,
            "failed": failed,
            "elapsed_ms": (time.time() - started) * 1000.0,
        }

    def _safe_options(self, options: dict[str, Any]) -> dict[str, Any]:
        """Copy options for introspection, masking credential-like keys."""
        return {
            name: (
                "<redacted>" if name.lower() in REDACTED_OPTION_KEYS else value
            )
            for name, value in options.items()
        }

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
                    "options": self._safe_options(item.options),
                }

            return result

    def __contains__(self, key: str) -> bool:
        return self.has(key)

    def __len__(self) -> int:
        return len(self._items)

    # ------------------------------------------------------------------
    # Internal resolution
    # ------------------------------------------------------------------

    def _resolve(self, key: str, params: dict[str, Any], *, mode: str = "value") -> str | Markup:
        """
        Shared resolver for get/get_markup/url/url_markup.

        Permanent cached items return preformatted values without a lock.
        File mtime checks are throttled by the mtime_interval option.
        """
        item = self._items.get(key)
        if item is None:
            if self._note_once(self._missing_logged, key):
                self._log("warning", "Injection key not registered: %s", key)
            return Markup("") if mode in ("markup", "url") else ""

        entry = self._cache.get(key)
        if entry is not None and item.cache == CACHE_PERMANENT:
            return self._entry_value(entry, mode)

        if item.kind == KIND_CALLABLE:
            return self._resolve_dynamic(item, key, params, mode=mode)

        try:
            if entry is not None and self._entry_fresh(item, entry):
                return self._entry_value(entry, mode)
            new_entry = self._build_entry(item)
        except Exception as exc:
            return self._resolve_error(item, key, entry, exc, mode=mode)

        if item.cache != CACHE_NONE:
            with self._lock:
                self._cache[key] = new_entry
        self._error_logged.discard(key)
        return self._entry_value(new_entry, mode)

    async def _aresolve(
        self,
        key: str,
        params: dict[str, Any],
        *,
        mode: str = "value",
    ) -> str | Markup:
        """
        Async resolver. Everything except async callables delegates to the
        synchronous path, so static kinds keep their exact fast path and no
        resolution logic is duplicated.
        """
        item = self._items.get(key)
        if item is None:
            return self._resolve(key, params, mode=mode)
        if item.kind != KIND_CALLABLE or not item.options.get("is_async"):
            return self._resolve(key, params, mode=mode)
        return await self._aresolve_async(item, key, params, mode=mode)

    async def _aresolve_async(
        self,
        item: InjectionItem,
        key: str,
        params: dict[str, Any],
        *,
        mode: str,
    ) -> str | Markup:
        """Resolve an async callable, caching per parameter signature."""
        if (
            item.options.get("scope", SCOPE_GLOBAL) == SCOPE_USER
            and not params.get("user_id")
        ):
            return self._resolve_error(
                item,
                key,
                None,
                ValueError(f"user-scoped injection '{key}' requires user_id"),
                mode=mode,
            )

        sig = self._dyn_sig(params)
        bucket = self._dyn_cache.get(key)
        entry = bucket.get(sig) if bucket is not None and sig is not None else None

        if entry is not None and item.cache == CACHE_PERMANENT:
            return self._entry_value(entry, mode)

        try:
            if entry is not None and self._entry_fresh(item, entry):
                return self._entry_value(entry, mode)
            new_entry = await self._abuild_entry(item, params)
        except Exception as exc:
            return self._resolve_error(item, key, entry, exc, mode=mode)

        if sig is not None and item.cache != CACHE_NONE:
            with self._lock:
                self._dyn_cache.setdefault(key, {})[sig] = new_entry
        self._error_logged.discard(key)
        return self._entry_value(new_entry, mode)

    @staticmethod
    def _dyn_sig(params: dict[str, Any]) -> str | None:
        """
        Stable cache signature for provider params.

        Empty params use the empty signature so a no-argument provider
        still lands in a single bucket. None means the params could not be
        serialized, in which case the result must not be cached.
        """
        if not params:
            return ""
        try:
            blob = json.dumps(
                params, sort_keys=True, separators=(",", ":"), default=str
            )
        except Exception:
            return None
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]

    def _resolve_dynamic(
        self,
        item: InjectionItem,
        key: str,
        params: dict[str, Any],
        *,
        mode: str,
    ) -> str | Markup:
        """
        Resolve a callable provider, caching per parameter signature.

        Callable entries live in _dyn_cache, never in _cache, so a
        parameterized call can never be served a plain-key entry. Provider
        failures use the same stale/fallback path as every other kind.
        """
        if (
            item.options.get("scope", SCOPE_GLOBAL) == SCOPE_USER
            and not params.get("user_id")
        ):
            return self._resolve_error(
                item,
                key,
                None,
                ValueError(f"user-scoped injection '{key}' requires user_id"),
                mode=mode,
            )

        sig = self._dyn_sig(params)
        bucket = self._dyn_cache.get(key)
        entry = bucket.get(sig) if bucket is not None and sig is not None else None

        if entry is not None and item.cache == CACHE_PERMANENT:
            return self._entry_value(entry, mode)

        try:
            if entry is not None and self._entry_fresh(item, entry):
                return self._entry_value(entry, mode)
            new_entry = self._build_entry(item, params)
        except Exception as exc:
            return self._resolve_error(item, key, entry, exc, mode=mode)

        if sig is not None and item.cache != CACHE_NONE:
            with self._lock:
                self._dyn_cache.setdefault(key, {})[sig] = new_entry
        self._error_logged.discard(key)
        return self._entry_value(new_entry, mode)

    def _entry_value(self, entry: CacheEntry, mode: str) -> str | Markup:
        """Return the preformatted cached value for the requested mode."""
        if mode == "raw":
            return entry.raw_text
        if mode == "markup":
            return entry.markup
        if mode == "url":
            return entry.url_markup
        return entry.value

    def _entry_fresh(self, item: InjectionItem, entry: CacheEntry) -> bool:
        """Check cache freshness without holding the registry lock."""
        if item.cache == CACHE_PERMANENT:
            return True
        if item.cache == CACHE_NONE:
            return False
        if item.cache == CACHE_MTIME:
            interval = float(item.options.get("mtime_interval", 1.0))
            now = time.time()
            if interval > 0 and entry.checked_at and now - entry.checked_at < interval:
                return True
            stat = self._stat_file_locked(item)
            if entry.mtime_ns == stat.st_mtime_ns and entry.size == stat.st_size:
                entry.checked_at = now
                return True
            return False
        if item.cache == CACHE_TTL:
            return entry.expires_at is not None and time.time() < entry.expires_at
        return False

    def _make_entry(
        self,
        item: InjectionItem,
        raw: Any,
        stat: os.stat_result | None,
    ) -> CacheEntry:
        """Precompute every output representation for a resolved raw value."""
        # A provider must return a value, not an awaitable. Without this
        # guard str(coroutine) is cached and, for markup output, injected
        # unescaped forever. Closing it first avoids a RuntimeWarning.
        if inspect.isawaitable(raw):
            close = getattr(raw, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
            raise ValueError(
                f"Injection '{item.key}' provider returned an awaitable; "
                f"a sync provider must return a value and an async provider "
                f"must be resolved with aget()/awarm()."
            )
        value = self._format_output(item, raw)
        raw_text = "" if raw is None else str(raw)
        markup = value if isinstance(value, Markup) else Markup(value)
        url_markup = Markup(escape(raw_text))
        now = time.time()
        expires_at = (
            now + float(item.options["ttl"])
            if item.cache == CACHE_TTL
            else None
        )
        return CacheEntry(
            raw=raw,
            value=value,
            markup=markup,
            raw_text=raw_text,
            url_markup=url_markup,
            mtime_ns=stat.st_mtime_ns if stat is not None else None,
            size=stat.st_size if stat is not None else None,
            checked_at=now,
            expires_at=expires_at,
        )

    def _build_entry(
        self,
        item: InjectionItem,
        params: dict[str, Any] | None = None,
    ) -> CacheEntry:
        """Read source once and precompute all output representations."""
        # Stat before read: if the file changes during read, the next stat
        # differs and forces a re-read, avoiding stale cached content.
        stat = self._stat_file_locked(item) if item.cache == CACHE_MTIME else None
        raw = self._read_source(item, params=params)
        return self._make_entry(item, raw, stat)

    async def _abuild_entry(
        self,
        item: InjectionItem,
        params: dict[str, Any] | None = None,
    ) -> CacheEntry:
        """Await an async provider and precompute its output representations."""
        provider = item.options.get("provider")
        if not callable(provider):
            raise ValueError(f"Callable injection '{item.key}' has no provider.")
        raw = await provider(**(params or {}))
        if inspect.isawaitable(raw):
            raise ValueError(
                f"Callable injection '{item.key}' provider returned an "
                f"awaitable; it must await its own inner coroutines."
            )
        return self._make_entry(item, raw, None)

    def _resolve_error(
        self,
        item: InjectionItem,
        key: str,
        entry: CacheEntry | None,
        exc: Exception,
        *,
        mode: str,
    ) -> str | Markup:
        """Fail soft: log once, serve bounded stale cache, otherwise fallback."""
        if self._note_once(self._error_logged, key):
            self._log("warning", "Injection resolve failed: key=%s error=%s", key, exc)
        if entry is not None:
            now = time.time()
            if entry.stale_since is None:
                entry.stale_since = now
            try:
                stale_ttl = float(item.options.get("stale_ttl", 300.0))
            except Exception:
                stale_ttl = 300.0
            if stale_ttl < 0 or now - entry.stale_since <= stale_ttl:
                return self._entry_value(entry, mode)
        if mode == "raw":
            return self._fallback_raw(item)
        if mode == "url":
            return Markup(escape(self._fallback_raw(item)))
        fallback = self._format_fallback(item)
        if mode == "markup":
            return fallback if isinstance(fallback, Markup) else Markup(fallback)
        return fallback

    def _read_source(
        self,
        item: InjectionItem,
        visiting: tuple[str, ...] = (),
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Read raw content from the registered source without registry lock."""
        if item.kind == KIND_INLINE:
            return item.content

        if item.kind == KIND_BUNDLE:
            return self._read_bundle(item, visiting)

        if item.kind == KIND_CALLABLE:
            provider = item.options.get("provider")
            if not callable(provider):
                raise ValueError(
                    f"Callable injection '{item.key}' has no provider."
                )
            if item.options.get("is_async"):
                raise ValueError(
                    f"Callable injection '{item.key}' has an async provider; "
                    f"resolve it with aget() or warm it with awarm()."
                )
            return provider(**(params or {}))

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

    def _read_bundle(
        self,
        item: InjectionItem,
        visiting: tuple[str, ...] = (),
    ) -> str:
        """
        Concatenate the raw content of every source key, in order.

        A source with a fresh cache entry is reused, so building a bundle
        never invokes an already-resolved provider a second time and the
        bundle agrees with the standalone key. Callable sources reuse their
        no-argument bucket. Sources without a fresh entry are read directly.

        A user-scoped callable can never be a bundle source. A bundle is a
        shared snapshot, so materializing per-user content into it would
        serve one user's value to everyone. The guard lives here as well as
        in _resolve_dynamic because _read_source is a second entry point to
        a provider and would otherwise bypass the scope check.

        A missing source fails the whole bundle; cycles are rejected instead
        of recursing forever.
        """
        if item.key in visiting:
            chain = " -> ".join(visiting + (item.key,))
            raise ValueError(f"Bundle cycle detected: {chain}")

        sources = item.options.get("sources") or ()
        separator = str(item.options.get("separator", ""))
        trail = visiting + (item.key,)
        parts: list[str] = []

        for source_key in sources:
            source_item = self._items.get(source_key)
            if source_item is None:
                raise ValueError(
                    f"Bundle '{item.key}' source not registered: {source_key}"
                )
            entry = self._cache.get(source_key)
            if source_item.kind == KIND_CALLABLE:
                if source_item.options.get("scope", SCOPE_GLOBAL) == SCOPE_USER:
                    raise ValueError(
                        f"Bundle '{item.key}' cannot source user-scoped key "
                        f"'{source_key}': bundles are shared snapshots."
                    )
                bucket = self._dyn_cache.get(source_key)
                entry = bucket.get("") if bucket is not None else None
            if entry is not None and self._entry_fresh(source_item, entry):
                raw = entry.raw
            else:
                raw = self._read_source(source_item, trail)
            parts.append("" if raw is None else str(raw))

        return separator.join(parts)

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

    def _stat_file_locked(self, item: InjectionItem) -> os.stat_result:
        """
        Stat file for mtime cache validation.

        The _locked suffix is historical; no registry lock is held here.
        """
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

    def _note_once(self, bucket: set[str], key: str) -> bool:
        """Return True once per key; evict arbitrary entries when bounded."""
        if key in bucket:
            return False
        if len(bucket) >= self._log_cache_max:
            try:
                bucket.pop()
            except KeyError:
                pass
        bucket.add(key)
        return True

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
    "KIND_BUNDLE",
    "KIND_CALLABLE",
    "OUTPUT_MARKUP",
    "OUTPUT_TEXT",
    "OUTPUT_ATTR",
    "OUTPUT_JSON",
    "OUTPUT_URL",
    "CACHE_PERMANENT",
    "CACHE_MTIME",
    "CACHE_TTL",
    "CACHE_NONE",
    "SCOPE_GLOBAL",
    "SCOPE_USER",
]