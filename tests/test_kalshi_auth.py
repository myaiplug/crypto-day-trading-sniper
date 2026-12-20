import base64

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, generate_private_key

from kalshi_combo.client import KalshiClient


def _message(headers, method, path):
    return (
        headers["KALSHI-ACCESS-TIMESTAMP"]
        + method.upper()
        + "/trade-api/v2"
        + path.split("?", 1)[0]
    ).encode("utf-8")


def _pem(key):
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def test_ed25519_inline_pem_uses_pairlock_environment_contract(monkeypatch):
    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("KALSHI_KEY_ID", "demo-key-id")
    monkeypatch.setenv("KALSHI_PRIVATE_KEY_PEM", _pem(private_key).replace("\n", "\\n"))
    monkeypatch.setenv("KALSHI_ENV", "demo")
    monkeypatch.delenv("KALSHI_API_KEY_ID", raising=False)
    monkeypatch.delenv("KALSHI_PRIVATE_KEY_PATH", raising=False)

    client = KalshiClient()
    assert client.authenticated is True
    assert client.demo is True
    headers = client._signature_headers("GET", "/communications/quotes?rfq_id=abc")
    signature = base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"])
    private_key.public_key().verify(
        signature,
        _message(headers, "GET", "/communications/quotes?rfq_id=abc"),
    )


def test_rsa_pem_file_supports_legacy_names_and_production_env(monkeypatch, tmp_path):
    private_key = generate_private_key(public_exponent=65537, key_size=2048)
    key_path = tmp_path / "kalshi.pem"
    key_path.write_text(_pem(private_key), encoding="utf-8")

    monkeypatch.delenv("KALSHI_KEY_ID", raising=False)
    monkeypatch.delenv("KALSHI_PRIVATE_KEY_PEM", raising=False)
    monkeypatch.setenv("KALSHI_API_KEY_ID", "legacy-key-id")
    monkeypatch.setenv("KALSHI_PRIVATE_KEY_PATH", str(key_path))
    monkeypatch.setenv("KALSHI_ENV", "production")
    monkeypatch.setenv("KALSHI_DEMO", "true")

    client = KalshiClient()
    assert client.authenticated is True
    assert client.demo is False
    assert client.base_url == "https://external-api.kalshi.com/trade-api/v2"

    headers = client._signature_headers("POST", "/communications/rfqs")
    signature = base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"])
    public_key = private_key.public_key()
    assert isinstance(private_key, RSAPrivateKey)
    public_key.verify(
        signature,
        _message(headers, "POST", "/communications/rfqs"),
        padding.PSS(
            mgf=padding.MGF1(hashes.SHA256()),
            salt_length=hashes.SHA256().digest_size,
        ),
        hashes.SHA256(),
    )


def test_rfqs_are_disabled_by_default_and_reject_production(monkeypatch):
    monkeypatch.delenv("KALSHI_RFQ_ENABLED", raising=False)
    monkeypatch.setenv("KALSHI_ENV", "production")
    client = KalshiClient(api_key_id="key", private_key_pem="not-a-real-key")
    with pytest.raises(RuntimeError, match="disabled"):
        client.create_rfq("COMBO-TICKER")
    monkeypatch.setenv("KALSHI_RFQ_ENABLED", "true")
    with pytest.raises(RuntimeError, match="restricted to Kalshi Demo"):
        client.create_rfq("COMBO-TICKER")


def test_demo_rfq_payload_is_fixed_point_and_gated(monkeypatch):
    monkeypatch.setenv("KALSHI_RFQ_ENABLED", "true")
    monkeypatch.setenv("KALSHI_ENV", "demo")
    client = KalshiClient(api_key_id="demo-key", private_key_pem="not-loaded-until-signing")
    captured = {}

    def fake_request(method, path, *, params=None, payload=None, auth=False):
        captured.update(method=method, path=path, payload=payload, auth=auth)
        return {"id": "rfq-id"}

    client.request = fake_request
    result = client.create_rfq("KXBTCETH-COMBO", contracts="1.25")
    assert result == {"id": "rfq-id"}
    assert captured["method"] == "POST"
    assert captured["path"] == "/communications/rfqs"
    assert captured["auth"] is True
    assert captured["payload"]["contracts_fp"] == "1.25"
    assert captured["payload"]["rest_remainder"] is False
    assert "target_cost_dollars" not in captured["payload"]

    with pytest.raises(ValueError, match="contracts"):
        client.create_rfq("KXBTCETH-COMBO", contracts="nan")
    with pytest.raises(ValueError, match="ticker"):
        client.create_rfq("bad ticker", contracts="1.00")


def test_combo_market_creation_requires_explicit_demo_gate(monkeypatch):
    monkeypatch.delenv("KALSHI_COMBO_MARKET_CREATION_ENABLED", raising=False)
    monkeypatch.setenv("KALSHI_ENV", "demo")
    client = KalshiClient(api_key_id="demo-key", private_key_pem="not-loaded-until-signing")
    with pytest.raises(RuntimeError, match="disabled"):
        client.create_combo_market("COLLECTION", [{"ticker": "BTC"}, {"ticker": "ETH"}])

    monkeypatch.setenv("KALSHI_COMBO_MARKET_CREATION_ENABLED", "true")
    monkeypatch.setenv("KALSHI_ENV", "production")
    production_client = KalshiClient(api_key_id="prod-key", private_key_pem="not-loaded-until-signing")
    with pytest.raises(RuntimeError, match="restricted to Kalshi Demo"):
        production_client.create_combo_market("COLLECTION", [{"ticker": "BTC"}, {"ticker": "ETH"}])
