"""The page's translations (app/static/locales) and the language preference."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi import APIRouter

from app.config import Settings
from app.errors import AppError
from app.main import create_app
from app.routers.preferences import LANGUAGE_KEY, SUPPORTED_LANGUAGES
from app.services.telegram_client import TelegramAuthError

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
LOCALES = STATIC / "locales"
CATALOGS = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(LOCALES.glob("*.json"))}
ENGLISH = CATALOGS["en"]

PLACEHOLDER = re.compile(r"\{(\w+)\}")
TAG = re.compile(r"<(/?)([a-zA-Z]+)([^>]*)>")
ALLOWED_TAGS = {"strong", "a", "br"}
# Every key starts with one of these; the scripts never build a key from pieces, so a search for these
# finds every key the page uses.
KEY_PREFIXES = (
    "common|nav|language|appearance|auth|setup|picker|hub|hero|detail|player|rows|ratings|settings|channels|"
    "movieInfo|findSettings|find|phoneSettings|account|mobile|errors|wait"
)
KEY_LITERAL = re.compile(r"[\"'`]((?:" + KEY_PREFIXES + r")\.[A-Za-z0-9_.]+)[\"'`]")


def _forms(value: str | dict[str, str]) -> dict[str, str]:
    return value if isinstance(value, dict) else {"": value}


def _keys_used_by_the_page() -> set[str]:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-html)?="([^"]+)"', html))
    for attrs in re.findall(r'data-i18n-attr="([^"]+)"', html):
        keys.update(pair.split("=", 1)[1].strip() for pair in attrs.split(";"))
    for script in ("app.js", "mobile.js"):
        keys.update(KEY_LITERAL.findall((STATIC / script).read_text(encoding="utf-8")))
    return keys


def _server_message_codes() -> set[str]:
    """Every code the server sends for the page to translate as errors.<code>.

    The page looks up an error's reason when it has one, else its code; state messages carry
    message_code. Read from the source so a new code can't ship without a translation.
    """
    found: set[str] = set()

    def strings(node: ast.AST) -> set[str]:
        return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}

    for path in (ROOT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                if "reason" in keywords:
                    found |= strings(keywords["reason"])
                elif "code" in keywords:
                    found |= strings(keywords["code"])
                for name in ("message_code", "callback_notice_code"):
                    if name in keywords:
                        found |= strings(keywords[name])
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "message_code" and value is not None:
                        found |= strings(value)
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id == "FIX_REFUSALS" and isinstance(node.value, ast.Dict):
                    found |= {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
                elif isinstance(target, ast.Name) and target.id == "_MSI_MESSAGES" and isinstance(node.value, ast.Dict):
                    found |= {v.elts[2].value for v in node.value.values if isinstance(v, ast.Tuple)}
                elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Call):
                    # phase, message, message_code = _MSI_MESSAGES.get(code, (..., ..., "default_code"))
                    names = [e.id if isinstance(e, ast.Name) else None for e in target.elts]
                    if "message_code" in names and len(node.value.args) == 2 and isinstance(node.value.args[1], ast.Tuple):
                        found |= strings(node.value.args[1].elts[names.index("message_code")])
    return found


# ---------------------------------------------------------------- the catalogs


def test_every_language_has_a_catalog_and_the_lists_agree() -> None:
    assert set(CATALOGS) == set(SUPPORTED_LANGUAGES)
    i18n_js = (STATIC / "i18n.js").read_text(encoding="utf-8")
    assert tuple(re.findall(r'\{ code: "([a-z]{2,3})"', i18n_js)) == SUPPORTED_LANGUAGES
    head = re.search(r"/\^\(([a-z|]+)\)\$/", (STATIC / "index.html").read_text(encoding="utf-8"))
    assert head is not None and tuple(head.group(1).split("|")) == SUPPORTED_LANGUAGES


def test_every_text_the_page_uses_is_in_english() -> None:
    used = _keys_used_by_the_page()
    assert sorted(used - set(ENGLISH)) == []


def test_the_pages_built_in_english_matches_the_catalog() -> None:
    """index.html carries English text for the moment before the catalogs load; it must say the same."""
    from html.parser import HTMLParser

    class Collector(HTMLParser):
        VOID = {"br", "img", "input", "use", "meta", "link", "path", "circle", "source", "track"}

        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.open: list[list] = []
            self.found: list[tuple[str, str]] = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            for pair in (attrs.get("data-i18n-attr") or "").split(";"):
                if pair:
                    name, key = (part.strip() for part in pair.split("=", 1))
                    if attrs.get(name) is not None:
                        self.found.append((f"{key} ({name})", attrs[name]))
            if tag not in self.VOID:
                self.open.append([tag, attrs.get("data-i18n"), []])

        def handle_endtag(self, tag):
            while self.open:
                name, key, parts = self.open.pop()
                text = "".join(parts)
                if key:
                    self.found.append((key, text))
                if self.open:
                    self.open[-1][2].append(text)
                if name == tag:
                    break

        def handle_data(self, data):
            if self.open:
                self.open[-1][2].append(data)

    collector = Collector()
    collector.feed((STATIC / "index.html").read_text(encoding="utf-8"))
    assert len(collector.found) > 150
    differ = []
    for label, text in collector.found:
        english = ENGLISH[label.split(" (")[0]]
        if isinstance(english, str) and " ".join(english.split()) != " ".join(text.split()):
            differ.append((label, text, english))
    assert differ == []


def test_english_has_no_unused_texts() -> None:
    # Errors are looked up by the code the server sends, so they don't appear in the scripts.
    unused = {key for key in set(ENGLISH) - _keys_used_by_the_page() if not key.startswith("errors.")}
    assert sorted(unused) == []


def test_every_server_message_code_has_a_text() -> None:
    codes = _server_message_codes()
    # The scan must find codes from each kind of source, or it has stopped working.
    assert {"flood_wait", "media_not_found", "fix_declined", "windows_only", "ts_install_policy",
            "ts_install_exit", "ts_not_running", "bot_no_reply", "other_website"} <= codes
    assert sorted(code for code in codes if f"errors.{code}" not in ENGLISH) == []


@pytest.mark.parametrize("language", [code for code in SUPPORTED_LANGUAGES if code != "en"])
def test_translation_matches_english(language: str) -> None:
    catalog = CATALOGS[language]
    assert sorted(set(ENGLISH) - set(catalog)) == [], "missing"
    assert sorted(set(catalog) - set(ENGLISH)) == [], "not in English"
    for key, english in ENGLISH.items():
        translated = catalog[key]
        assert isinstance(translated, dict) == isinstance(english, dict), key
        if isinstance(english, dict):
            assert set(translated) == set(english), key
        blanks = {name for text in _forms(english).values() for name in PLACEHOLDER.findall(text)}
        english_tags = sorted(TAG.findall(next(iter(_forms(english).values()))))
        for text in _forms(translated).values():
            assert text.strip(), key
            assert set(PLACEHOLDER.findall(text)) == blanks, key
            if key.endswith("_html"):
                assert sorted(TAG.findall(text)) == english_tags, key


@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_markup_only_in_html_texts_and_only_safe_tags(language: str) -> None:
    for key, value in CATALOGS[language].items():
        for text in _forms(value).values():
            tags = TAG.findall(text)
            if not key.endswith("_html"):
                assert "<" not in text and ">" not in text, key
                continue
            assert {name.lower() for _, name, _ in tags} <= ALLOWED_TAGS, key
            for _, name, attrs in tags:
                if name == "a" and attrs:
                    assert re.search(r'href="https://', attrs), key
                    assert 'rel="noopener noreferrer"' in attrs, key
            # Blanks in markup texts are escaped unless their name says they hold markup.
            for blank in PLACEHOLDER.findall(text):
                assert blank in {"phone", "account", "icon_html"}, (key, blank)


@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_plural_texts_have_the_languages_categories(language: str) -> None:
    # Intl.PluralRules gives "one" and "other" for English, Malayalam and Hindi.
    for key, value in CATALOGS[language].items():
        if isinstance(value, dict):
            assert set(value) == {"one", "other"}, key
            assert all("{count}" in text for text in value.values()), key


# ---------------------------------------------------------------- the language preference


def _app(tmp_path: Path):
    return create_app(Settings(_env_file=None, data_dir=tmp_path / "data", host="127.0.0.1"))


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000")


async def test_language_is_unset_until_chosen(tmp_path: Path) -> None:
    async with _client(_app(tmp_path)) as client:
        body = (await client.get("/api/preferences")).json()
    assert body == {"language": None, "supported_languages": list(SUPPORTED_LANGUAGES)}


async def test_choosing_a_language_saves_it(tmp_path: Path) -> None:
    app = _app(tmp_path)
    async with _client(app) as client:
        saved = await client.put("/api/preferences", json={"language": "ml"})
        assert saved.status_code == 200
        assert saved.json()["language"] == "ml"
        assert (await client.get("/api/preferences")).json()["language"] == "ml"
        assert (await client.put("/api/preferences", json={"language": "hi"})).json()["language"] == "hi"
    # Kept across restarts: it's in the database, not in memory.
    async with _client(_app(tmp_path)) as client:
        assert (await client.get("/api/preferences")).json()["language"] == "hi"


@pytest.mark.parametrize("body", [{"language": "fr"}, {"language": "ML"}, {"language": ""}, {"language": None}, {}])
async def test_unsupported_languages_are_refused(tmp_path: Path, body: dict) -> None:
    app = _app(tmp_path)
    async with _client(app) as client:
        assert (await client.put("/api/preferences", json=body)).status_code == 422
        assert (await client.get("/api/preferences")).json()["language"] is None


async def test_a_stored_language_that_is_no_longer_offered_is_ignored(tmp_path: Path) -> None:
    app = _app(tmp_path)
    app.state.hub_store.set_config(LANGUAGE_KEY, "xx")
    async with _client(app) as client:
        assert (await client.get("/api/preferences")).json()["language"] is None


async def test_signing_out_keeps_the_language(tmp_path: Path) -> None:
    app = _app(tmp_path)
    store = app.state.hub_store
    store.set_config("bot_peer", "@some_bot")
    async with _client(app) as client:
        await client.put("/api/preferences", json={"language": "ml"})
        assert (await client.post("/api/auth/logout")).status_code == 200
        assert (await client.get("/api/preferences")).json()["language"] == "ml"
    assert store.get_config("bot_peer") is None


# ---------------------------------------------------------------- errors the page can translate


async def test_errors_carry_a_code_reason_and_values(tmp_path: Path) -> None:
    app = _app(tmp_path)
    router = APIRouter()

    @router.get("/test/flood")
    async def flood() -> None:
        raise TelegramAuthError("Wait.", status_code=429, code="flood", reason="flood_wait", params={"seconds": 300})

    @router.get("/test/plain")
    async def plain() -> None:
        raise TelegramAuthError("That code isn't right.", code="code_invalid")

    @router.get("/test/app")
    async def app_error() -> None:
        raise AppError("VLC didn't open (error 5).", 500, code="vlc_launch_failed", params={"code": 5})

    app.include_router(router)
    async with _client(app) as client:
        flood_reply = await client.get("/test/flood")
        plain_reply = await client.get("/test/plain")
        app_reply = await client.get("/test/app")
        media_reply = await client.post(
            "/api/hub/media/-100123/999999/progress", json={"position_seconds": 10, "duration_seconds": 100}
        )
        mobile_reply = await client.get("/api/mobile/info", headers={"Origin": "https://evil.example"})

    assert flood_reply.status_code == 429
    assert flood_reply.json() == {"detail": "Wait.", "code": "flood", "reason": "flood_wait", "params": {"seconds": 300}}
    # Without a reason of its own, the reason is the code.
    assert plain_reply.json() == {"detail": "That code isn't right.", "code": "code_invalid", "reason": "code_invalid"}
    assert app_reply.status_code == 500
    assert app_reply.json() == {"detail": "VLC didn't open (error 5).", "code": "vlc_launch_failed", "params": {"code": 5}}
    assert media_reply.status_code == 404
    assert media_reply.json()["code"] == "media_not_found"
    assert mobile_reply.status_code == 403
    assert mobile_reply.json()["code"] == "other_website"
