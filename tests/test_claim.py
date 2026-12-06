"""Unit tests for token vault, claim page assets, and claim HTTP surface."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from MatrixMetaBot import ClaimWeb as claim_web
from MatrixMetaBot.ClaimVault import (
    TokenVault,
    generate_code,
    hash_code,
)
from MatrixMetaBot.ClaimWeb import ClaimWeb, claim_asset, claim_page_html
from MatrixMetaBot.models import ClaimError, ClaimPayload


class ClaimVaultTests(unittest.TestCase):
    def test_encrypt_decrypt_roundtrip(self):
        vault = TokenVault("unit-test-secret")
        token = "syt_abcdefghijklmnopqrstuvwxyz"
        encrypted = vault.encrypt(token)
        self.assertNotIn(token, encrypted)
        self.assertEqual(vault.decrypt(encrypted), token)

    def test_wrong_key_cannot_decrypt(self):
        first = TokenVault("first-secret")
        second = TokenVault("second-secret")
        encrypted = first.encrypt("secret-token")
        with self.assertRaises(ValueError):
            second.decrypt(encrypted)

    def test_codes_are_random_and_hashed(self):
        a = generate_code()
        b = generate_code()
        self.assertTrue(a.startswith("mbc_"))
        self.assertNotEqual(a, b)
        self.assertEqual(hash_code(a), hash_code(a))
        self.assertNotEqual(hash_code(a), hash_code(b))
        self.assertNotIn(a, hash_code(a))


class ClaimVaultAutoKeyTests(unittest.TestCase):
    def test_missing_secret_generates_and_reuses_key_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / "nested" / "claim.key"
            with patch.dict(os.environ, {"MATRIXMETABOT_SECRET_KEY": ""}):
                first = TokenVault(key_path=key_path)
                encrypted = first.encrypt("secret-token")
                generated = key_path.read_bytes()
                second = TokenVault(key_path=key_path)

            self.assertEqual(generated, key_path.read_bytes())
            self.assertEqual(second.decrypt(encrypted), "secret-token")
            self.assertEqual(second.key_source, str(key_path))
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)

    def test_explicit_secret_does_not_create_key_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / "claim.key"
            vault = TokenVault("configured-secret", key_path=key_path)

            self.assertEqual(vault.key_source, "config/env")
            self.assertFalse(key_path.exists())

    def test_environment_secret_does_not_create_key_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / "claim.key"
            with patch.dict(
                os.environ,
                {"MATRIXMETABOT_SECRET_KEY": "environment-secret"},
            ):
                vault = TokenVault(key_path=key_path)

            self.assertEqual(vault.key_source, "config/env")
            self.assertFalse(key_path.exists())

    def test_invalid_key_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / "claim.key"
            key_path.write_bytes(b"not-a-fernet-key")
            with patch.dict(os.environ, {"MATRIXMETABOT_SECRET_KEY": ""}):
                with self.assertRaises(ValueError):
                    TokenVault(key_path=key_path)


class ClaimPageAssetTests(unittest.TestCase):
    def test_page_and_assets_are_separated(self):
        html = claim_page_html()
        css, css_type = claim_asset("claim.css")
        js, js_type = claim_asset("claim.js")

        self.assertIn('lang="zh-CN"', html)
        self.assertIn('href="claim.css"', html)
        self.assertIn('src="claim.js"', html)
        self.assertIn("noindex", html)
        self.assertNotIn("<style", html)
        self.assertNotIn(" onclick=", html)
        self.assertNotIn("user-scalable=no", html)

        self.assertIn("text/css", css_type)
        self.assertIn("javascript", js_type)
        self.assertIn(b":focus-visible", css)
        self.assertNotIn(b"outline: none", css)
        self.assertIn(b"prefers-reduced-motion", css)
        self.assertNotIn(b"transition: all", css)
        self.assertIn(b"color-scheme: dark", css)

        self.assertIn(b"api/claim", js)
        self.assertIn(b"location.hash", js)
        self.assertIn(b"textContent", js)
        self.assertIn(b"referrerPolicy", js)
        self.assertIn(b"credentials", js)
        self.assertIn(b"beforeunload", js)
        self.assertNotIn(b"innerHTML", js)
        self.assertNotIn(b"location.search", js.split(b"history.replaceState")[0])

    def test_page_has_accessible_form_contract(self):
        html = claim_page_html()
        self.assertIn('for="project"', html)
        self.assertIn('for="access_token"', html)
        self.assertIn('id="status"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('aria-describedby="warning status"', html)
        self.assertIn('type="password"', html)
        self.assertIn('autocomplete="off"', html)
        self.assertIn('aria-busy', claim_asset("claim.js")[0].decode("utf-8"))
        self.assertIn('role="note"', html)


class FakeDistribution:
    def __init__(self, web_dir):
        self.web_dir = web_dir
        self.files = [Path("../../../share/MatrixMetaBot/web/claim.html")]

    def locate_file(self, relative):
        return self.web_dir / Path(str(relative)).name


class ClaimAssetLocationTests(unittest.TestCase):
    def setUp(self):
        claim_web._asset_root.cache_clear()
        claim_web._asset_bytes.cache_clear()

    def tearDown(self):
        claim_web._asset_root.cache_clear()
        claim_web._asset_bytes.cache_clear()

    def test_source_checkout_web_dir_is_used(self):
        root = claim_web._asset_root()
        self.assertTrue((root / "claim.html").is_file())

    def test_web_dir_environment_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("claim.html", "claim.css", "claim.js"):
                (root / name).write_bytes(name.encode("ascii"))
            with patch.dict(os.environ, {claim_web._WEB_DIR_ENV: str(root)}):
                css, _ = claim_asset("claim.css")

        self.assertEqual(css, b"claim.css")

    def test_installed_data_file_is_a_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "share" / "MatrixMetaBot" / "web"
            with patch.dict(os.environ, {claim_web._WEB_DIR_ENV: ""}):
                with patch.object(
                    claim_web.metadata,
                    "distribution",
                    return_value=FakeDistribution(installed),
                ):
                    candidates = list(claim_web._candidate_web_dirs())

        self.assertIn(installed, candidates)

    def test_target_install_share_dir_is_a_candidate(self):
        expected = (
            Path(claim_web.__file__).resolve().parent.parent
            / "share"
            / "MatrixMetaBot"
            / "web"
        )
        with patch.dict(os.environ, {claim_web._WEB_DIR_ENV: ""}):
            candidates = list(claim_web._candidate_web_dirs())

        self.assertIn(expected, candidates)

    def test_share_prefix_is_a_fallback(self):
        with patch.dict(os.environ, {claim_web._WEB_DIR_ENV: ""}):
            with patch.object(
                claim_web.metadata,
                "distribution",
                side_effect=claim_web.metadata.PackageNotFoundError,
            ):
                with patch.object(
                    claim_web.sysconfig,
                    "get_path",
                    return_value="/opt/erispulse",
                ):
                    candidates = list(claim_web._candidate_web_dirs())

        self.assertIn(Path("/opt/erispulse/share/MatrixMetaBot/web"), candidates)


class FakeRequest:
    def __init__(self, payload):
        self.payload = payload

    async def json(self):
        return self.payload


class FakeLogger:
    def error(self, *args, **kwargs):
        return None


class FakeProvisioner:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    async def claim(self, code):
        if self.error is not None:
            raise self.error
        return self.payload


def make_web(provisioner):
    return ClaimWeb(
        provisioner_getter=lambda: provisioner,
        translate=lambda key, **kwargs: key,
        logger=FakeLogger(),
    )


class ClaimWebTests(unittest.IsolatedAsyncioTestCase):
    async def test_claim_returns_public_payload(self):
        payload = ClaimPayload(
            project="weather",
            backend="synapse",
            user_id="@weather_bot:example.org",
            homeserver="https://matrix.example.org",
            access_token="syt_secret",
            device_id="META-0123456789ABCDEF",
            token_expires_at=None,
        )
        web = make_web(FakeProvisioner(payload=payload))
        body, status, headers = await web.claim(FakeRequest({"code": "mbc_test"}))
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["access_token"], "syt_secret")
        self.assertIn("no-store", headers["Cache-Control"])

    async def test_missing_code_is_rejected(self):
        web = make_web(FakeProvisioner())
        body, status, _ = await web.claim(FakeRequest({}))
        self.assertEqual(status, 404)
        self.assertFalse(body["ok"])

    async def test_claim_error_maps_to_not_found(self):
        web = make_web(FakeProvisioner(error=ClaimError("expired", code="claim_invalid")))
        body, status, _ = await web.claim(FakeRequest({"code": "mbc_test"}))
        self.assertEqual(status, 404)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"], "claim_invalid")

    async def test_missing_provisioner_is_unavailable(self):
        web = make_web(None)
        body, status, _ = await web.claim(FakeRequest({"code": "mbc_test"}))
        self.assertEqual(status, 503)
        self.assertFalse(body["ok"])


if __name__ == "__main__":
    unittest.main()
