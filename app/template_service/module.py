"""
Template Service Module - Central hub for Jinja2 templating, theme management,
static asset mounting, and menu registry.
"""
from pathlib import Path
from massir.core.interfaces import IModule, ModuleContext
from massir.core.hook_types import SystemHook
from .manager import TemplateManager, MenuManager, AssetService
import json

from .injection import InjectionRegistry


class TemplateServiceModule(IModule):
    """
    Template service module.
    Provides template_service, menu_manager, and asset_service to other modules.
    """

    async def start(self, context: ModuleContext):
        """Get services, initialize managers, register services, mount static files, and register routes."""
        logger = context.services.get("core_logger")
        http_api = context.services.get("http_api")
        
        if logger:
            logger.log("TemplateService module started", tag="template")

        module_dir = Path(__file__).parent.resolve()
        templates_dir = module_dir / "templates"
        
        template_manager = TemplateManager(templates_dir=templates_dir, logger=logger)
        menu_manager = MenuManager(logger)
        asset_service = AssetService(logger)
        app_root = getattr(context, "app_dir", "") or ""
        inject_roots = [module_dir]
        if app_root:
            inject_roots.append(Path(app_root).resolve() / "assets")
        else:
            if logger:
                logger.log(
                    "context.app_dir unavailable; root assets/ NOT allowed",
                    level="WARNING", tag="template",
                )
        inject_service = InjectionRegistry(
            logger=logger,
            allowed_roots=inject_roots,
        )
        template_manager.set_injection_registry(inject_service)
        
        context.services.set("template_service", template_manager)
        context.services.set("menu_manager", menu_manager)
        context.services.set("asset_service", asset_service)
        context.services.set("inject_service", inject_service)

        # TASK 80.5a — shared icon library (server-side inline injection).
        # These SVGs are read from disk and inlined into HTML; the browser
        # never requests them, so no static mount is required. They live
        # under module_dir, which is already an allowed root.
        icons_dir = module_dir / "static" / "assets" / "icons"
        shared_icons = (
            ("icon.check-bold", "check-bold.svg"),
            ("icon.lock", "lock.svg"),
            ("icon.check", "check.svg"),
            ("icon.shield", "shield.svg"),
            ("icon.user", "user.svg"),
            ("icon.star", "star.svg"),
            ("icon.mail", "mail.svg"),
            ("icon.box", "box.svg"),
            ("icon.plus", "plus.svg"),
            ("icon.clock", "clock.svg"),
            ("icon.phone", "phone.svg"),
            ("icon.pin", "pin.svg"),
            ("icon.info", "info.svg"),
            ("icon.arrow-right", "arrow-right.svg"),
            ("icon.arrow-left-16", "arrow-left-16.svg"),
            ("icon.dollar", "dollar.svg"),
            ("icon.gear", "gear.svg"),
            ("icon.grid", "grid.svg"),
            ("icon.shield-bold", "shield-bold.svg"),
            ("icon.star-bold", "star-bold.svg"),
            ("icon.pin-14", "pin-14.svg"),
            ("icon.info-bold", "info-bold.svg"),
            ("icon.shield-check", "shield-check.svg"),
            ("icon.chart-line", "chart-line.svg"),
            ("icon.calendar", "calendar.svg"),
            ("icon.target", "target.svg"),
            ("icon.card", "card.svg"),
            ("icon.plus-24", "plus-24.svg"),
            ("icon.bank-card", "bank-card.svg"),
            ("icon.power-arc", "power-arc.svg"),
            ("icon.circle-check", "circle-check.svg"),
            ("icon.info-22", "info-22.svg"),
            ("icon.trash", "trash.svg"),
            ("icon.monitor", "monitor.svg"),
            ("icon.bank", "bank.svg"),
            ("icon.alert-triangle", "alert-triangle.svg"),
            ("icon.logout-14", "logout-14.svg"),
            ("icon.smartphone", "smartphone.svg"),
            ("icon.display", "display.svg"),
            ("icon.info-thin", "info-thin.svg"),
            ("icon.menu", "menu.svg"),
            ("icon.shield-check-thin", "shield-check-thin.svg"),
            ("icon.chevron-up", "chevron-up.svg"),
            ("icon.chevron-down", "chevron-down.svg"),
            ("icon.chat", "chat.svg"),
            ("icon.upload", "upload.svg"),
            ("icon.check-10", "check-10.svg"),
            ("icon.badge-check", "badge-check.svg"),
            ("icon.badge-check-16", "badge-check-16.svg"),
            ("icon.trash-lines", "trash-lines.svg"),
            ("icon.trash-16", "trash-16.svg"),
            ("icon.home", "home.svg"),
            ("icon.arrow-left-14", "arrow-left-14.svg"),
            ("icon.dollar-14", "dollar-14.svg"),
            ("icon.card-coin-14", "card-coin-14.svg"),
            ("icon.refresh-14", "refresh-14.svg"),
            ("icon.star-14", "star-14.svg"),
            ("icon.globe-14", "globe-14.svg"),
            ("icon.card-coin", "card-coin.svg"),
            ("icon.user-lead", "user-lead.svg"),
            ("icon.lock-lead", "lock-lead.svg"),
            ("icon.mail-lead", "mail-lead.svg"),
            ("icon.phone-lead", "phone-lead.svg"),
            ("icon.check-heavy", "check-heavy.svg"),
            ("icon.chevron-up-10", "chevron-up-10.svg"),
            ("icon.chevron-down-10", "chevron-down-10.svg"),
            ("icon.dollar-circle", "dollar-circle.svg"),
            ("icon.briefcase", "briefcase.svg"),
            ("icon.info-inverted", "info-inverted.svg"),
            ("icon.bell", "bell.svg"),
            ("icon.info-18", "info-18.svg"),
            ("icon.row-arrow-16", "row-arrow-16.svg"),
            ("icon.search-empty", "search-empty.svg"),
            ("icon.help", "help.svg"),
            ("icon.logout", "logout.svg"),
            ("icon.chevrons-left", "chevrons-left.svg"),
            ("icon.search-2", "search-2.svg"),
            ("icon.chev", "chev.svg"),
            ("icon.eye", "eye.svg"),
            ("icon.eye-off", "eye-off.svg"),
            ("icon.bang", "bang.svg"),
        )
        for icon_key, icon_file in shared_icons:
            try:
                inject_service.register(
                    icon_key,
                    "file",
                    path=icons_dir / icon_file,
                    output="markup",
                    cache="permanent",
                    module_name="template_service",
                    tags=("icon", "svg", "shared"),
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"shared icon registration failed: {icon_key}: {exc}",
                        level="WARNING", tag="template",
                    )
        if logger:
            logger.log(
                f"shared icon library registered ({len(shared_icons)} icons)",
                tag="template",
            )
        # TASK 80.5t — slot variants for web-component icon slots.
        # Derived from the base SVG at startup so geometry is never
        # duplicated on disk. Static shipped assets only: a variant is
        # frozen at startup, so editing a base file needs a restart.
        slot_variants = (
            ("icon.grid-slot", "icon.grid"),
            ("icon.clock-slot", "icon.clock"),
            ("icon.dollar-circle-slot", "icon.dollar-circle"),
            ("icon.chart-line-slot", "icon.chart-line"),
            ("icon.briefcase-slot", "icon.briefcase"),
            ("icon.chat-slot", "icon.chat"),
            ("icon.gear-slot", "icon.gear"),
        )
        for variant_key, base_key in slot_variants:
            try:
                base_svg = inject_service.url(base_key)
                if not base_svg.startswith("<svg "):
                    raise ValueError(f"base '{base_key}' is not an SVG")
                inject_service.register(
                    variant_key,
                    "inline",
                    content=base_svg.replace("<svg ", '<svg slot="icon" ', 1),
                    output="markup",
                    module_name="template_service",
                    tags=("icon", "svg", "shared", "slot"),
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"slot variant failed: {variant_key}: {exc}",
                        level="WARNING", tag="template",
                    )
        if logger:
            logger.log(
                f"slot variants registered ({len(slot_variants)})",
                tag="template",
            )

        # TASK 80.8i — fragment variants for templates whose <svg> wrapper
        # must keep page-specific attributes (e.g. an id used as a JS hook).
        # Derived at startup from the base file, so the shape lives in one
        # place. Same freeze-at-startup contract as slot variants.
        frag_variants = (
            ("icon.eye-frag", "icon.eye"),
        )
        for frag_key, base_key in frag_variants:
            try:
                base_svg = inject_service.url(base_key)
                if not base_svg.startswith("<svg ") or not base_svg.endswith("</svg>"):
                    raise ValueError(f"base '{base_key}' is not an SVG")
                inject_service.register(
                    frag_key,
                    "inline",
                    content=base_svg[
                        base_svg.index(">") + 1 : base_svg.rindex("</svg>")
                    ].strip(),
                    output="markup",
                    module_name="template_service",
                    tags=("icon", "svg", "fragment"),
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"fragment variant failed: {frag_key}: {exc}",
                        level="WARNING", tag="template",
                    )
        if logger:
            logger.log(
                f"fragment variants registered ({len(frag_variants)})",
                tag="template",
            )

        # TASK 80.8a — client-side icon payload.
        # Fragments only: every JS component keeps its own <svg> wrapper,
        # so stroke-width and sizing stay exactly as they are today.
        # output="json" uses the HTML-safe escaper, so the payload is safe
        # inside a <script> block. permanent + warm = built once at boot.
        js_icon_keys = (
            "icon.info-22",
            "icon.alert-triangle",
            "icon.info-inverted",
            "icon.circle-check",
            "icon.lock",
            "icon.chat",
            "icon.chevron-up",
            "icon.bank-card",
            "icon.clock",
            "icon.dollar",
            "icon.chart-line",
            "icon.briefcase",
            "icon.bell",
            "icon.info-18",
            "icon.row-arrow-16",
            "icon.search-empty",
            "icon.help",
            "icon.logout",
            "icon.chevrons-left",
            "icon.search-2",
            "icon.box",
            "icon.plus",
            "icon.menu",
            "icon.user",
            "icon.gear",
            "icon.shield",
            "icon.chevron-down",
            "icon.chevron-up-10",
            "icon.chevron-down-10",
            "icon.chev",
            "icon.eye",
            "icon.eye-off",
            "icon.bang",
            "icon.check-bold",
            "icon.info",
        )

        def _icon_paths() -> dict:
            out = {}
            for key in js_icon_keys:
                raw = inject_service.url(key)
                if not raw.startswith("<svg ") or not raw.endswith("</svg>"):
                    continue
                out[key] = raw[raw.index(">") + 1 : raw.rindex("</svg>")].strip()
            return out

        try:
            inject_service.register(
                "js.icon_paths",
                "callable",
                provider=_icon_paths,
                output="json",
                cache="permanent",
                module_name="template_service",
                tags=("js", "icons", "payload"),
            )
        except Exception as exc:
            if logger:
                logger.log(
                    f"js icon payload registration failed: {exc}",
                    level="WARNING", tag="template",
                )

        # TASK 80.8d — full-SVG payload for Pattern A sites.
        # Fragments (js.icon_paths) serve wrapper-based consumers.
        # Full markup (js.icons) serves sites that embed the entire <svg>.
        def _icons_full() -> dict:
            out = {}
            for key in js_icon_keys:
                raw = inject_service.url(key)
                if not raw.startswith("<svg ") or not raw.endswith("</svg>"):
                    continue
                out[key] = raw
            return out

        try:
            inject_service.register(
                "js.icons",
                "callable",
                provider=_icons_full,
                output="json",
                cache="permanent",
                module_name="template_service",
                tags=("js", "icons", "payload"),
            )
        except Exception as exc:
            if logger:
                logger.log(
                    f"js full-icon payload registration failed: {exc}",
                    level="WARNING", tag="template",
                )

        # TASK 80.10c — version for cache busting
        manifest_path = module_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        app_version = manifest["version"].replace(".", "_")
        inject_service.register(
            "template_service.app.version",
            "inline",
            content=app_version,
            output="text",
            cache="permanent",
            module_name="template_service",
            tags=("version",),
        )

        # TASK 80.6a2 — pay provider cost at boot, not on first request.
        # Shipped icons are permanent-cached, so this reads each file once
        # for the whole process lifetime.
        warm_report = inject_service.warm()
        if logger:
            logger.log(
                f"injection cache warmed: {warm_report['warmed']} keys in "
                f"{warm_report['elapsed_ms']:.1f}ms "
                f"(failed={len(warm_report['failed'])})",
                tag="template",
            )
        
        if not http_api:
            if logger:
                logger.log("http_api not available, cannot start template_service", 
                              level="ERROR", tag="template")
            return

        # TASK 80.10c — payload endpoint
        @http_api.get("/ramz-icons.v{version}.js")
        async def ramz_icons_js(version: str):
            if version != app_version:
                return http_api.PlainTextResponse("Not found", status_code=404)

            icons = str(inject_service.get("js.icons"))
            paths = str(inject_service.get("js.icon_paths"))

            js = f"""
window.__ramz = window.__ramz || {{}};
window.__ramz.icons = {icons};
window.__ramz.iconPaths = {paths};
"""

            return http_api.PlainTextResponse(
                content=js,
                media_type="application/javascript",
                headers={"Cache-Control": "public, max-age=31536000, immutable"},
            )

        if logger:
            logger.log(
                f"payload endpoint registered: /ramz-icons.v{app_version}.js",
                level="INFO", tag="template",
            )

        static_dir = module_dir / "static"

        try:
            if hasattr(http_api, 'app') and hasattr(http_api, 'StaticFiles'):
                # Provide per-module static directory registration capability.
                # These mounts are registered immediately when other modules call them,
                # so they take precedence over the generic /static fallback.
                def register_module_static_directory(module_name: str, directory: str):
                    dir_path = Path(directory).resolve()
                    url_prefix = f"/static/{module_name}"
                    try:
                        http_api.app.mount(
                            url_prefix,
                            http_api.StaticFiles(directory=str(dir_path)),
                            name=f"{module_name}_static"
                        )
                        template_manager.module_static_dirs[module_name] = str(dir_path)
                        if logger:
                            logger.log(f"Module static mounted at {url_prefix} (module: {module_name})", tag="template")
                    except Exception as e:
                        if logger:
                            logger.log(f"Error mounting static for module '{module_name}': {e}", level="ERROR", tag="template")
                
                template_manager.register_module_static_directory = register_module_static_directory

                # Root-level assets/ — public attachments outside module trees.
                # Distinct prefix from /static, so it mounts immediately.
                if app_root:
                    assets_dir = Path(app_root).resolve() / "assets"
                    if assets_dir.is_dir():
                        try:
                            http_api.app.mount(
                                "/assets",
                                http_api.StaticFiles(directory=str(assets_dir)),
                                name="root_assets",
                            )
                            if logger:
                                logger.log(
                                    f"Root assets mounted at /assets ({assets_dir})",
                                    tag="template",
                                )
                        except Exception as e:
                            if logger:
                                logger.log(
                                    f"Error mounting /assets: {e}",
                                    level="ERROR", tag="template",
                                )

                # Defer mounting the catch-all /static until after all modules have started.
                # In Starlette/FastAPI, mounts are checked in registration order and the
                # first prefix match wins, so specific paths like /static/user_panel must
                # be registered before the generic /static fallback.
                def _mount_fallback_static():
                    try:
                        http_api.app.mount(
                            "/static", 
                            http_api.StaticFiles(directory=str(static_dir)), 
                            name="template_service_static"
                        )
                        if logger:
                            logger.log("Static files mounted at /static", tag="template")
                    except Exception as e:
                        if logger:
                            logger.log(f"Error mounting fallback static files: {e}", level="ERROR", tag="template")

                app = context.get_app()
                if app:
                    app.register_hook(SystemHook.ON_ALL_MODULES_STARTED, _mount_fallback_static)
                else:
                    _mount_fallback_static()
            else:
                if logger:
                    logger.log("http_api does not expose app or StaticFiles for mounting", 
                                  level="WARNING", tag="template")
        except Exception as e:
            if logger:
                logger.log(f"Error mounting static files: {e}", level="ERROR", tag="template")

        @http_api.get("/favicon.ico", include_in_schema=False)
        async def favicon():
            favicon_url = asset_service.get_url("favicon")
            return http_api.RedirectResponse(url=favicon_url, status_code=302)
        
        if logger:
            logger.log("TemplateService module started successfully", tag="template")

    async def stop(self, context: ModuleContext):
        """Cleanup resources."""
        logger = context.services.get("core_logger")
        if logger:
            logger.log("TemplateService module stopped", tag="template")
