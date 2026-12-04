"""ProvisioningPolicy defaults, bounds, normalization and signature tests."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from MatrixMetaBot.config import (
    DEFAULT_AVATAR_MAX_BYTES,
    DEFAULT_CLAIM_TTL_MINUTES,
    DEFAULT_CLEANUP_INTERVAL_SECONDS,
    DEFAULT_LOCALPART_SUFFIX,
    DEFAULT_PROFILE_TOKEN_TTL_SECONDS,
    DEFAULT_PROJECT_TOKEN_TTL_DAYS,
    MAX_AVATAR_MAX_BYTES,
    MAX_CLAIM_TTL_MINUTES,
    MAX_CLEANUP_INTERVAL_SECONDS,
    MAX_PROFILE_TOKEN_TTL_SECONDS,
    MAX_PROJECT_TOKEN_TTL_DAYS,
    MIN_AVATAR_MAX_BYTES,
    MIN_CLAIM_TTL_MINUTES,
    MIN_CLEANUP_INTERVAL_SECONDS,
    MIN_PROFILE_TOKEN_TTL_SECONDS,
    MIN_PROJECT_TOKEN_TTL_DAYS,
    MasConfig,
    MatrixMetaBotConfig,
)
from MatrixMetaBot.models import ConfigError
from MatrixMetaBot.ProvisioningPolicy import ProvisioningPolicy


class PolicyDefaultsTests(unittest.TestCase):
    def test_defaults_are_centralized(self):
        policy = ProvisioningPolicy.from_config(MatrixMetaBotConfig())
        self.assertEqual(policy.backend, "auto")
        self.assertEqual(policy.claim_ttl_minutes, DEFAULT_CLAIM_TTL_MINUTES)
        self.assertEqual(
            policy.cleanup_interval_seconds,
            DEFAULT_CLEANUP_INTERVAL_SECONDS,
        )
        self.assertEqual(
            policy.project_token_ttl_days,
            DEFAULT_PROJECT_TOKEN_TTL_DAYS,
        )
        self.assertEqual(
            policy.profile_token_ttl_seconds,
            DEFAULT_PROFILE_TOKEN_TTL_SECONDS,
        )
        self.assertEqual(policy.localpart_suffix, DEFAULT_LOCALPART_SUFFIX)
        self.assertEqual(policy.avatar_max_bytes, DEFAULT_AVATAR_MAX_BYTES)
        self.assertEqual(policy.auto_join_rooms, ())
        self.assertFalse(policy.mas_configured)
        self.assertFalse(policy.mas_partial)

    def test_low_values_are_clamped(self):
        policy = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(
                claim_ttl_minutes=0,
                cleanup_interval_seconds=1,
                project_token_ttl_days=-10,
                profile_token_ttl_seconds=1,
                avatar_max_bytes=1,
            )
        )
        self.assertEqual(policy.claim_ttl_minutes, MIN_CLAIM_TTL_MINUTES)
        self.assertEqual(policy.cleanup_interval_seconds, MIN_CLEANUP_INTERVAL_SECONDS)
        self.assertEqual(policy.project_token_ttl_days, MIN_PROJECT_TOKEN_TTL_DAYS)
        self.assertEqual(policy.profile_token_ttl_seconds, MIN_PROFILE_TOKEN_TTL_SECONDS)
        self.assertEqual(policy.avatar_max_bytes, MIN_AVATAR_MAX_BYTES)

    def test_high_values_are_clamped(self):
        policy = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(
                claim_ttl_minutes=999999,
                cleanup_interval_seconds=999999,
                project_token_ttl_days=999999,
                profile_token_ttl_seconds=999999,
                avatar_max_bytes=999999999,
            )
        )
        self.assertEqual(policy.claim_ttl_minutes, MAX_CLAIM_TTL_MINUTES)
        self.assertEqual(policy.cleanup_interval_seconds, MAX_CLEANUP_INTERVAL_SECONDS)
        self.assertEqual(policy.project_token_ttl_days, MAX_PROJECT_TOKEN_TTL_DAYS)
        self.assertEqual(policy.profile_token_ttl_seconds, MAX_PROFILE_TOKEN_TTL_SECONDS)
        self.assertEqual(policy.avatar_max_bytes, MAX_AVATAR_MAX_BYTES)


class PolicyNormalizationTests(unittest.TestCase):
    def test_strings_and_reserved_names_are_normalized(self):
        policy = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(
                backend=" MAS ",
                admin_account=" meta ",
                public_base_url=" https://bot.example.org ",
                localpart_suffix=" ",
                default_avatar_mxc=" mxc://example.org/avatar ",
                auto_join_rooms=[
                    " #auto:example.org ",
                    "!other:example.org",
                    "#auto:example.org",
                    "",
                ],
                reserved_localparts=["Admin_Bot", " root ", ""],
            )
        )
        self.assertEqual(policy.backend, "mas")
        self.assertEqual(policy.admin_account, "meta")
        self.assertEqual(policy.public_base_url, "https://bot.example.org")
        self.assertEqual(policy.localpart_suffix, DEFAULT_LOCALPART_SUFFIX)
        self.assertEqual(policy.default_avatar_mxc, "mxc://example.org/avatar")
        self.assertEqual(
            policy.auto_join_rooms,
            ("#auto:example.org", "!other:example.org"),
        )
        self.assertEqual(policy.reserved_localparts, frozenset({"admin_bot", "root"}))

    def test_invalid_backend_is_a_config_error(self):
        with self.assertRaises(ConfigError) as ctx:
            ProvisioningPolicy.from_config(MatrixMetaBotConfig(backend="nope"))
        self.assertEqual(ctx.exception.code, "config_error")

    def test_mas_env_fallback_is_normalized(self):
        with patch.dict(
            os.environ,
            {
                "MATRIXMETABOT_MAS_BASE_URL": "https://mas.example",
                "MATRIXMETABOT_MAS_CLIENT_ID": "id",
                "MATRIXMETABOT_MAS_CLIENT_SECRET": "secret",
            },
        ):
            policy = ProvisioningPolicy.from_config(MatrixMetaBotConfig())
        self.assertTrue(policy.mas_configured)
        self.assertFalse(policy.mas_partial)

    def test_dynamic_mas_client_is_enabled_by_default(self):
        policy = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(
                mas=MasConfig(base_url="https://mas.example")
            )
        )
        self.assertTrue(policy.mas.dynamic_client)
        self.assertTrue(policy.mas_configured)
        self.assertFalse(policy.mas_partial)
        self.assertFalse(policy.mas_static_client)

    def test_dynamic_mas_client_without_base_url_is_not_configured(self):
        policy = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(mas=MasConfig(dynamic_client=True))
        )
        self.assertFalse(policy.mas_configured)
        self.assertFalse(policy.mas_partial)

    def test_dynamic_mas_client_env_fallback(self):
        with patch.dict(
            os.environ,
            {
                "MATRIXMETABOT_MAS_BASE_URL": "https://mas.example",
                "MATRIXMETABOT_MAS_DYNAMIC_CLIENT": "true",
                "MATRIXMETABOT_MAS_CLIENT_URI": "https://bot.example.com",
            },
        ):
            policy = ProvisioningPolicy.from_config(MatrixMetaBotConfig())
        self.assertTrue(policy.mas_configured)
        self.assertTrue(policy.mas.dynamic_client)
        self.assertEqual(policy.mas.client_uri, "https://bot.example.com")


class PolicySignatureTests(unittest.TestCase):
    def test_signature_tracks_backend_relevant_fields(self):
        base = ProvisioningPolicy.from_config(MatrixMetaBotConfig())
        changed = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(project_token_ttl_days=30)
        )
        self.assertEqual(base.signature(), base.signature())
        self.assertNotEqual(base.signature(), changed.signature())

    def test_signature_covers_mas_connection_fields(self):
        base = ProvisioningPolicy.from_config(MatrixMetaBotConfig())
        changed = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(admin_account="other")
        )
        self.assertNotEqual(base.signature(), changed.signature())


if __name__ == "__main__":
    unittest.main()
