"""HTML page routes."""

from __future__ import annotations

from flask import Blueprint, redirect, render_template, request, url_for

from security.auth import clear_login_session, get_current_user, has_any_panel_user
from security.csrf import get_csrf_token

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def index():
    if not has_any_panel_user():
        return redirect(url_for("pages.setup_page"))
    if get_current_user() is None:
        return redirect(url_for("pages.login_page"))
    return redirect(url_for("pages.dashboard_page"))


@pages_bp.route("/setup")
def setup_page():
    if has_any_panel_user():
        return redirect(url_for("pages.login_page"))
    return render_template("auth.html", mode="setup", csrf_token=get_csrf_token())


@pages_bp.route("/login")
def login_page():
    if not has_any_panel_user():
        return redirect(url_for("pages.setup_page"))
    if get_current_user() is not None:
        return redirect(url_for("pages.dashboard_page"))
    next_url = request.args.get("next", "/dashboard")
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/dashboard"
    return render_template("auth.html", mode="login", next_url=next_url, csrf_token=get_csrf_token())


@pages_bp.route("/logout", methods=["GET", "POST"])
def logout_page():
    clear_login_session()
    return redirect(url_for("pages.login_page"))


@pages_bp.route("/dashboard")
def dashboard_page():
    if not has_any_panel_user():
        return redirect(url_for("pages.setup_page"))
    user = get_current_user()
    if user is None:
        return redirect(url_for("pages.login_page", next=request.path))
    return render_template(
        "index.html",
        user=user.to_safe_dict(),
        csrf_token=get_csrf_token(),
        initial_view="overview",
        initial_account_id=None,
    )


@pages_bp.route("/accounts/<int:account_id>")
def account_settings_page(account_id: int):
    if not has_any_panel_user():
        return redirect(url_for("pages.setup_page"))
    user = get_current_user()
    if user is None:
        return redirect(url_for("pages.login_page", next=request.path))
    return render_template(
        "index.html",
        user=user.to_safe_dict(),
        csrf_token=get_csrf_token(),
        initial_view="account-settings",
        initial_account_id=account_id,
    )
