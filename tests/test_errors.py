"""Error code → user-facing copy mapping tests."""

from __future__ import annotations

import unittest

from MatrixMetaBot.errors import error_key, public_message
from MatrixMetaBot.models import ClaimError, ProvisionError


def translate(key: str, **kwargs) -> str:
    return key if not kwargs else f"{key}:{kwargs}"


class ErrorKeyTests(unittest.TestCase):
    def test_domain_codes_have_a_user_message(self):
        codes = [
            "admin_account_missing",
            "admin_required",
            "admin_user_created",
            "avatar_url_admin_only",
            "backend_auth_failed",
            "backend_config_incomplete",
            "backend_conflict",
            "backend_mismatch",
            "backend_not_found",
            "backend_not_ready",
            "backend_readback_failed",
            "backend_temp_token_missing",
            "backend_token_missing",
            "backend_unavailable",
            "backend_whoami_failed",
            "claim_invalid",
            "claim_unavailable",
            "client_unavailable",
            "config_error",
            "delivery_failed",
            "invalid_avatar",
            "invalid_display_name",
            "invalid_localpart",
            "invalid_owner",
            "invalid_project",
            "invalid_request",
            "invalid_suffix",
            "localpart_taken",
            "mas_admin_unavailable",
            "mas_auth_failed",
            "mas_client_not_admin",
            "mas_client_registration_failed",
            "mas_device_id_invalid",
            "mas_request_rejected",
            "mas_scope_invalid",
            "mas_scope_template_invalid",
            "mas_scope_template_missing",
            "mas_user_id_missing",
            "matrix_adapter_missing",
            "missing_flag_value",
            "module_not_loaded",
            "project_exists",
            "project_not_found",
            "public_url_insecure",
            "public_url_missing",
            "remote_owner_denied",
            "reserved_localpart",
            "synapse_admin_required",
            "usage_avatar",
            "usage_rename",
            "usage_transfer",
            "vault_error",
        ]
        for code in codes:
            with self.subTest(code=code):
                self.assertNotEqual(error_key(code), "generic_error")

    def test_unknown_code_falls_back_to_generic(self):
        self.assertEqual(error_key("totally_unknown"), "generic_error")
        exc = ProvisionError("secret detail", code="totally_unknown")
        self.assertEqual(public_message(exc, translate), "generic_error:{'error': 'see logs'}")


class PublicMessageTests(unittest.TestCase):
    def test_params_are_passed_to_translation(self):
        exc = ProvisionError(
            "already exists",
            code="project_exists",
            params={"project": "weather"},
        )
        self.assertEqual(
            public_message(exc, translate),
            "project_exists:{'project': 'weather'}",
        )

    def test_claim_error_uses_claim_key(self):
        exc = ClaimError("expired", code="claim_invalid")
        self.assertEqual(public_message(exc, translate), "claim_invalid")


if __name__ == "__main__":
    unittest.main()
