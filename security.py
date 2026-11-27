"""
AnnaSaathi - small Flask security helpers (no extra packages): session login guard + CSRF token.

Wire-up in app.py
    from security import csrf_token, check_csrf, login_required, role_required
    app.secret_key = os.environ["SECRET_KEY"]                 # never hard-code; debug=False in production
    app.before_request(check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token
  every POST form:  <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
  login:            session["uid"] = user.id; session["role"] = user.role      (check the password with werkzeug.security.check_password_hash)
  never use `|safe` on user text in templates (Jinja autoescape is the XSS defence).
"""
import secrets
from functools import wraps
from flask import abort, redirect, request, session


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    if request.method == "POST":
        sent = request.form.get("_csrf", "")
        if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
            abort(400, "Bad or missing form token. Reload the page and try again.")


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "uid" not in session:
            return redirect("/login")
        return f(*a, **kw)
    return wrapper


def role_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if "uid" not in session:
                return redirect("/login")
            if session.get("role") not in roles:
                abort(403)
            return f(*a, **kw)
        return wrapper
    return deco
