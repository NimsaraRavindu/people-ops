# Copyright (c) 2026 WSO2 LLC. (https://www.wso2.com).
#
# WSO2 LLC. licenses this file to you under the Apache License,
# Version 2.0 (the "License"); you may not use this file except
# in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Unit tests for JWT validation, claim extraction, and JWKS signature verification."""

import base64
import json
import time
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from jwt.algorithms import RSAAlgorithm

from src.auth.jwt import (
    extract_email_from_jwt,
    is_permitted_dev_environment,
    reset_jwks_cache,
    resolve_token,
)


def _encode_segment(data: dict) -> str:
    raw = json.dumps(data).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def test_extract_email_rejects_none_alg_and_expired_tokens(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("TOKEN_VALIDATOR_ENABLED", "false")

    now = int(time.time())
    # 1. alg: none rejected
    tok_none = (
        f"{_encode_segment({'alg': 'none'})}."
        f"{_encode_segment({'email': 'a@wso2.com', 'exp': now + 300})}.sig"
    )
    assert extract_email_from_jwt(tok_none) == ""

    # 2. Expired token beyond 60s clock skew rejected
    tok_exp = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'a@wso2.com', 'exp': now - 120})}.sig"
    )
    assert extract_email_from_jwt(tok_exp) == ""

    # 2b. Token expired 30s ago accepted within default 60s clock skew leeway
    tok_skew = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'skew@wso2.com', 'exp': now - 30})}.sig"
    )
    assert extract_email_from_jwt(tok_skew) == "skew@wso2.com"

    # 3. Valid dev token extracts email
    tok_ok = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'alice@wso2.com', 'exp': now + 300})}.sig"
    )
    assert extract_email_from_jwt(f"Bearer {tok_ok}") == "alice@wso2.com"


def test_extract_email_with_jwks_rsa_verification(monkeypatch):
    reset_jwks_cache()
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("CHOREO_JWKS_URL", "https://jwks.example.test/.wellknown/jwks")

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    jwk_dict = json.loads(RSAAlgorithm.to_jwk(public_key))
    jwk_dict["kid"] = "kid-2026"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"

    pem_private = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    signed_token = jwt.encode(
        {"email": "verified.user@wso2.com", "exp": int(time.time()) + 600},
        pem_private,
        algorithm="RS256",
        headers={"kid": "kid-2026"},
    )

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"keys": [jwk_dict]}

    with patch("src.auth.jwt.httpx.Client.get", return_value=_FakeResp()):
        assert extract_email_from_jwt(signed_token) == "verified.user@wso2.com"


def test_resolve_token_only_uses_dev_staging_in_dev(monkeypatch):
    monkeypatch.setenv("DEV_STAGING_TOKEN", "dev-fallback-jwt")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("ENV", "development")
    assert is_permitted_dev_environment() is True
    assert resolve_token("") == "dev-fallback-jwt"

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ENV", "production")
    assert is_permitted_dev_environment() is False
    assert resolve_token("") == ""


def test_extract_email_enforces_issuer_and_audience_with_jwks(monkeypatch):
    reset_jwks_cache()
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("CHOREO_JWKS_URL", "https://jwks.example.test/.wellknown/jwks")
    monkeypatch.setenv(
        "CHOREO_ISSUER",
        "https://gateway.api.choreo.dev, https://api.asgardeo.io/t/wso2/oauth2/token",
    )
    monkeypatch.setenv("CHOREO_AUDIENCE", "onewso2-client, google-chat-client")

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    jwk_dict = json.loads(RSAAlgorithm.to_jwk(public_key))
    jwk_dict["kid"] = "kid-iss-aud"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"

    pem_private = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"keys": [jwk_dict]}

    def _sign(payload: dict) -> str:
        return jwt.encode(
            payload,
            pem_private,
            algorithm="RS256",
            headers={"kid": "kid-iss-aud"},
        )

    exp = int(time.time()) + 600
    with patch("src.auth.jwt.httpx.Client.get", return_value=_FakeResp()):
        # 1. Valid single string aud + allowed iss -> accepted
        tok_valid_str_aud = _sign({
            "email": "alice@wso2.com",
            "exp": exp,
            "iss": "https://gateway.api.choreo.dev",
            "aud": "onewso2-client",
        })
        assert extract_email_from_jwt(tok_valid_str_aud) == "alice@wso2.com"

        # 2. Valid list aud + second allowed iss -> accepted
        tok_valid_list_aud = _sign({
            "email": "bob@wso2.com",
            "exp": exp,
            "iss": "https://api.asgardeo.io/t/wso2/oauth2/token",
            "aud": ["other-service", "google-chat-client"],
        })
        assert extract_email_from_jwt(tok_valid_list_aud) == "bob@wso2.com"

        # 3. Missing iss -> rejected
        tok_missing_iss = _sign({
            "email": "alice@wso2.com",
            "exp": exp,
            "aud": "onewso2-client",
        })
        assert extract_email_from_jwt(tok_missing_iss) == ""

        # 4. Wrong iss -> rejected
        tok_wrong_iss = _sign({
            "email": "alice@wso2.com",
            "exp": exp,
            "iss": "https://evil.example.com",
            "aud": "onewso2-client",
        })
        assert extract_email_from_jwt(tok_wrong_iss) == ""

        # 5. Missing aud -> rejected
        tok_missing_aud = _sign({
            "email": "alice@wso2.com",
            "exp": exp,
            "iss": "https://gateway.api.choreo.dev",
        })
        assert extract_email_from_jwt(tok_missing_aud) == ""

        # 6. Wrong aud -> rejected
        tok_wrong_aud = _sign({
            "email": "alice@wso2.com",
            "exp": exp,
            "iss": "https://gateway.api.choreo.dev",
            "aud": "unauthorized-app",
        })
        assert extract_email_from_jwt(tok_wrong_aud) == ""


def test_extract_email_enforces_issuer_and_audience_in_dev_mode(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("TOKEN_VALIDATOR_ENABLED", "false")
    monkeypatch.setenv("CHOREO_ISSUER", "https://gateway.api.choreo.dev")
    monkeypatch.setenv("CHOREO_AUDIENCE", "policy-client")

    now = int(time.time())
    tok_bad = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'dev@wso2.com', 'exp': now + 300, 'iss': 'wrong', 'aud': 'policy-client'})}.sig"
    )
    assert extract_email_from_jwt(tok_bad) == ""

    tok_good = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'dev@wso2.com', 'exp': now + 300, 'iss': 'https://gateway.api.choreo.dev', 'aud': 'policy-client'})}.sig"
    )
    assert extract_email_from_jwt(tok_good) == "dev@wso2.com"


def test_extract_email_accepts_json_array_audience_and_wso2_apim_issuer(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("TOKEN_VALIDATOR_ENABLED", "false")
    monkeypatch.setenv("CHOREO_ISSUER", "wso2.org/products/am")
    monkeypatch.setenv(
        "CHOREO_AUDIENCE",
        '["Xap_lFT66m38K3q4gznq87WzHSwa","YW2Q2KbBWLYB5_AkKxSN3U8WSHUa"]',
    )

    now = int(time.time())
    tok_ok = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'nimsara@wso2.com', 'exp': now + 300, 'iss': 'wso2.org/products/am', 'aud': 'YW2Q2KbBWLYB5_AkKxSN3U8WSHUa'})}.sig"
    )
    assert extract_email_from_jwt(tok_ok) == "nimsara@wso2.com"


def test_extract_email_fails_closed_on_malformed_allowlists(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("TOKEN_VALIDATOR_ENABLED", "false")

    now = int(time.time())
    tok = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'alice@wso2.com', 'exp': now + 300, 'iss': 'wso2.org/products/am', 'aud': 'other-aud'})}.sig"
    )

    for bad_val in ('[123]', '[" "]', '[]', '[bad-json', ',,,'):
        monkeypatch.setenv("CHOREO_AUDIENCE", bad_val)
        monkeypatch.delenv("CHOREO_ISSUER", raising=False)
        assert extract_email_from_jwt(tok) == "", f"expected {bad_val!r} to fail closed"

        monkeypatch.delenv("CHOREO_AUDIENCE", raising=False)
        monkeypatch.setenv("CHOREO_ISSUER", bad_val)
        assert extract_email_from_jwt(tok) == "", f"expected issuer {bad_val!r} to fail closed"


def test_extract_email_rejects_infinite_and_nan_clock_skew(monkeypatch):
    from src.config import settings

    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("TOKEN_VALIDATOR_ENABLED", "false")
    monkeypatch.delenv("CHOREO_ISSUER", raising=False)
    monkeypatch.delenv("CHOREO_AUDIENCE", raising=False)

    now = int(time.time())
    expired_tok = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'alice@wso2.com', 'exp': now - 300})}.sig"
    )

    # Non-finite values from env must fall back to 60s, rejecting 300s-expired token
    for bad_skew in ("inf", "-inf", "nan", "-10", "not-a-number"):
        monkeypatch.setenv("JWT_CLOCK_SKEW_SECONDS", bad_skew)
        assert extract_email_from_jwt(expired_tok) == ""

    # Non-finite values from settings must also fall back to 60s
    monkeypatch.delenv("JWT_CLOCK_SKEW_SECONDS", raising=False)
    monkeypatch.setattr(settings, "JWT_CLOCK_SKEW_SECONDS", float("inf"))
    assert extract_email_from_jwt(expired_tok) == ""

    # Finite value 0 still disables leeway cleanly
    monkeypatch.setenv("JWT_CLOCK_SKEW_SECONDS", "0")
    recently_expired = (
        f"{_encode_segment({'alg': 'RS256'})}."
        f"{_encode_segment({'email': 'alice@wso2.com', 'exp': now - 10})}.sig"
    )
    assert extract_email_from_jwt(recently_expired) == ""
