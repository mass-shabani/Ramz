"""
Panel Routes — HTTP endpoints for the user panel.

Endpoints:
    GET  /panel            → renders the full panel shell (sidebar + topbar + container)
    POST /panel/{view}     → returns an HTML fragment for the requested view
                             (used by the content-container component)

Extensions are resolved via component_service.prepare_context() and
injected into the template context under "ui_extensions".

All framework access (Request, Response classes, etc.) is obtained from the
`http_api` argument supplied by the module, so no direct FastAPI imports are
needed.
"""
from typing import Any


# ============================================================
# View registry
# ------------------------------------------------------------
# Maps the path segment after "/panel/" to the partial template
# that should be rendered. Add new entries as pages are ported.
# ============================================================
VIEW_TEMPLATES = {
    "dashboard": "partials/dashboard-content.html",
    # "analytics":   "partials/analytics-content.html",
    # "predictions": "partials/predictions-content.html",
    # "markets":     "partials/markets-content.html",
    # "portfolio":   "partials/portfolio-content.html",
    # "alerts":      "partials/alerts-content.html",
    # "settings":    "partials/settings-content.html",
}


# ============================================================
# Helpers
# ============================================================
def _get_current_user(request):
    """Return the authenticated user object from the session, or None."""
    try:
        return request.session.get("user") if hasattr(request, "session") else None
    except Exception:
        return None


def _display_name(user) -> str:
    """Best-effort human-readable name for the user."""
    if user is None:
        return "User"
    if isinstance(user, dict):
        return user.get("full_name") or user.get("username") or "User"
    return (
        getattr(user, "full_name", None)
        or getattr(user, "username", None)
        or "User"
    )


def _initials(name: str) -> str:
    if not name:
        return "U"
    parts = [p for p in name.strip().split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return name[:2].upper()


# ============================================================
# Session guard
# ============================================================
async def _check_session(request, db_service, auth_service, logger):
    """
    Return None if the session is valid.
    Return a response (RedirectResponse or JSON 401) if not.
    """
    user = _get_current_user(request)
    if not user:
        return None   # handled by caller-specific redirect

    user_id = user.get("user_id") if isinstance(user, dict) else None
    if not user_id:
        try:
            request.session.clear()
        except Exception:
            pass
        return None

    # 1. Enabled check
    try:
        enabled = db_service and await db_service.is_user_enabled(user_id)
    except Exception:
        enabled = True

    if not enabled:
        if logger:
            logger.log(
                f"Session invalidated for user_id={user_id} (disabled)",
                level="WARNING", tag="panel",
            )
        try:
            request.session.clear()
        except Exception:
            pass
        return "session_invalid"

    # 2. Revoked session check
    try:
        session_id = request.session.get("session_id")
    except Exception:
        session_id = None

    if session_id and db_service:
        try:
            valid = await db_service.is_session_valid(session_id)
        except Exception:
            valid = True

        if not valid:
            if logger:
                logger.log(
                    f"Session revoked for user_id={user_id}",
                    level="WARNING", tag="panel",
                )
            try:
                request.session.clear()
            except Exception:
                pass
            return "session_invalid"

    return None


# ============================================================
# Route registration
# ============================================================
def register_routes(
    http_api: Any,
    panel_service: Any,
    message_service: Any,
    logger: Any,
    db_service: Any = None,
    component_service: Any = None,
    app: Any = None,
    template_service: Any = None,
):
    """
    Register user panel routes with the HTTP API.
    """

    async def _render_error_page(status_code, title, message):
        """
        Render a styled error page (uses message_service first, then
        template_service error.html, then plain HTML).
        """
        # 1. Prefer message_service
        if message_service:
            try:
                html = await message_service.render_message(
                    status_code=status_code,
                    title=title,
                    message=message,
                    message_type="error",
                )
                return http_api.HTMLResponse(
                    content=html, status_code=status_code
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"message_service.render_message failed: {exc}",
                        level="WARNING", tag="panel",
                    )

        # 2. Fallback to template_service error.html
        if template_service:
            try:
                html = await template_service.render(
                    "error.html",
                    context={
                        "status_code": status_code,
                        "title":       title,
                        "message":     message,
                        "module_name": "template_service",
                    },
                )
                return http_api.HTMLResponse(
                    content=html, status_code=status_code
                )
            except Exception:
                pass

        # 3. Plain text last resort
        return http_api.HTMLResponse(
            content=f"<h1>{status_code}</h1><p>{title}</p><p>{message}</p>",
            status_code=status_code,
        )

    # ------------------------------------------------------------
    # GET /panel — full panel shell
    # ------------------------------------------------------------
    @http_api.get("/panel", response_class=http_api.HTMLResponse)
    async def panel_view(request: http_api.Request):
        """
        Render the panel shell (sidebar + topbar + empty container).
        The container will asynchronously request the initial view.
        """
        current_user = _get_current_user(request)
        if not current_user:
            return http_api.RedirectResponse(url="/login", status_code=302)

        # Full session validation (enabled + not revoked)
        check = await _check_session(request, db_service, None, logger)
        if check == "session_invalid":
            return http_api.RedirectResponse(url="/", status_code=302)

        user_id = (
            current_user.get("user_id")
            if isinstance(current_user, dict)
            else None
        )

        # ------------------------------------------------------------
        # Access check — "user_panel.view"
        # ------------------------------------------------------------
        try:
            allowed = await db_service.has_access(user_id, "user_panel.view")
        except Exception:
            allowed = False

        if not allowed:
            return await _render_error_page(
                status_code=403,
                title="Access denied",
                message=(
                    "You do not have permission to access the user panel. "
                    "If you believe this is a mistake, please contact an "
                    "administrator."
                ),
            )

        # ------------------------------------------------------------
        # Build context and resolve extensions
        # ------------------------------------------------------------
        # Content scripts map (URL path → [script src]) for the
        # content-container. Populated by modules via
        # component_service.register_content_script().
        try:
            content_scripts_map = (
                component_service.get_content_scripts()
                if component_service
                and hasattr(component_service, "get_content_scripts")
                else {}
            )
        except Exception:
            content_scripts_map = {}

        # TASK 79.10 — section routing.
        # `/panel?section=X` selects which partial is loaded initially.
        # The mapping is centralized here so adding a new section (e.g.
        # "coin" detail in TASK 79.11) only needs a new entry here; the
        # template and JS pick it up automatically via `section_endpoints`.
        section_endpoints = {
            "dashboard":   "/panel/dashboard",
            "markets":     "/crypto/coins/partials/list",
            "analytics":   "/panel/analytics",
            "predictions": "/panel/predictions",
            "portfolio":   "/panel/portfolio",
            "alerts":      "/panel/alerts",
            "settings":    "/panel/settings",
            # TASK 79.11.1 — "coin" is special: it requires a
            # `canonical` query param, so the full endpoint URL is
            # resolved per-request below instead of from this map.
        }
        try:
            requested_section = (
                request.query_params.get("section") or ""
            ).strip().lower()
        except Exception:
            requested_section = ""

        valid_sections = set(section_endpoints.keys()) | {"coin"}
        active_section = (
            requested_section
            if requested_section in valid_sections
            else "dashboard"
        )

        # TASK 79.12b — market variant for the markets section.
        # `/panel?section=markets&market=fiat` loads the fiat
        # placeholder; any other market value (or none) falls back
        # to cryptocurrency.
        active_market = "crypto"

        if active_section == "coin":
            try:
                canonical = (
                    request.query_params.get("canonical") or ""
                ).strip().upper()
            except Exception:
                canonical = ""
            if canonical:
                initial_endpoint = (
                    f"/crypto/coins/partials/detail?canonical={canonical}"
                )
            else:
                # TASK 79.12h2 — no dashboard fallback. The shell
                # renders with an empty canonical; coin_detail.js
                # resolves it client-side (last-opened → first
                # coin from the picker).
                initial_endpoint = "/crypto/coins/partials/detail"
        elif active_section == "markets":
            try:
                _m = (
                    request.query_params.get("market") or "crypto"
                ).strip().lower()
            except Exception:
                _m = "crypto"
            if _m == "fiat":
                active_market    = "fiat"
                initial_endpoint = "/crypto/coins/partials/fiat"
            else:
                active_market    = "crypto"
                initial_endpoint = "/crypto/coins/partials/list"
        else:
            initial_endpoint = section_endpoints[active_section]

        context = {
            "module_name":         "user_panel",
            "current_user":        current_user,
            "user_name":           _display_name(current_user),
            "user_initials":       _initials(_display_name(current_user)),
            "initial_endpoint":    initial_endpoint,
            "active_section":      active_section,
            "active_market":       active_market,
            "section_endpoints":   section_endpoints,
            "content_scripts_map": content_scripts_map,
        }

        if component_service:
            try:
                await component_service.prepare_context(
                    template_context=context,
                    points=[
                        "ui.user_menu.items",
                        "ui.sidebar.items",
                        "ui.dashboard.widgets",
                    ],
                    user_id=user_id,
                    db_service=db_service,
                    app=app,
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"prepare_context failed: {exc}",
                        level="WARNING", tag="panel",
                    )

        try:
            html_content = await panel_service.render_panel_view(
                "dashboard.html",
                context,
                request,
            )
            return http_api.HTMLResponse(content=html_content)

        except Exception as e:
            if logger:
                logger.log(f"Error rendering panel shell: {e}", level="ERROR", tag="panel")
            if message_service:
                error_html = await message_service.render_message(
                    status_code=500,
                    title="Internal Server Error",
                    message="Failed to load panel. Please try again later.",
                    message_type="error"
                )
                return http_api.HTMLResponse(content=error_html, status_code=500)
            return http_api.HTMLResponse(
                content="<h1>500 — Internal Server Error</h1><p>Failed to load panel.</p>",
                status_code=500,
            )

    # ------------------------------------------------------------
    # POST /panel/{view} — content fragment loader
    # ------------------------------------------------------------
    @http_api.post("/panel/{view}", response_class=http_api.HTMLResponse)
    async def panel_partial(request: http_api.Request, view: str):
        """
        Return an HTML fragment for the requested view.

        Called by the <content-container> Lit component when a sidebar
        item is clicked. The returned HTML replaces the container's
        inner content without a full page reload.
        """
        current_user = _get_current_user(request)
        if not current_user:
            return http_api.JSONResponse(
                content={"status": "session_revoked", "message": "Session expired."},
                status_code=401,
            )

        # Full session validation
        check = await _check_session(request, db_service, None, logger)
        if check == "session_invalid":
            return http_api.JSONResponse(
                content={"status": "session_revoked", "message": "Session revoked."},
                status_code=401,
            )

        user_id = (
            current_user.get("user_id")
            if isinstance(current_user, dict)
            else None
        )

        # ------------------------------------------------------------
        # Access check — "user_panel.view"
        # ------------------------------------------------------------
        try:
            allowed = await db_service.has_access(user_id, "user_panel.view")
        except Exception:
            allowed = False

        if not allowed:
            return http_api.JSONResponse(
                content={"status": "no_access", "message": "Access denied."},
                status_code=403,
            )

        # --- Look up the partial template ---
        template_name = VIEW_TEMPLATES.get(view)
        if not template_name:
            if message_service:
                error_html = await message_service.render_message(
                    status_code=404,
                    title="Page Not Found",
                    message="The page you are looking for does not exist.",
                    message_type="error"
                )
                return http_api.HTMLResponse(content=error_html, status_code=404)
            return http_api.HTMLResponse(
                content="<div class='card'><p>Page not available yet.</p></div>",
                status_code=404,
            )

        # --- Render ---

        context = {
            "module_name": "user_panel",
            "user_name":   _display_name(current_user),
        }

        if component_service:
            try:
                await component_service.prepare_context(
                    template_context=context,
                    points=["ui.user_menu.items", "ui.dashboard.widgets"],
                    user_id=user_id,
                    db_service=db_service,
                    app=app,
                )
            except Exception:
                pass

        try:
            html_content = await panel_service.render_panel_view(
                template_name,
                context,
                request,
            )
            return http_api.HTMLResponse(content=html_content)

        except Exception as e:
            if logger:
                logger.log(
                    f"Error rendering partial '{view}': {e}",
                    level="ERROR",
                    tag="panel",
                )
            if message_service:
                error_html = await message_service.render_message(
                    status_code=500,
                    title="Internal Server Error",
                    message="Failed to load content. Please try again later.",
                    message_type="error"
                )
                return http_api.HTMLResponse(content=error_html, status_code=500)
            return http_api.HTMLResponse(
                content="<div class='card'><p>Failed to load content.</p></div>",
                status_code=500,
            )
