from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SYNTEGRA_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "staging", "prod"] = "dev"
    # mysql+asyncmy://user:pass@writer:3306/  (prod: RDS for MySQL 9.7 LTS Multi-AZ writer endpoint)
    database_url: str = "sqlite+aiosqlite:///./syntegra-dev.db"
    database_reader_url: str | None = None  # Multi-AZ cluster reader endpoint for dashboards/search
    residency_region: str = "af-south-1"
    sql_echo: bool = False
    # Dev-only sign-in (POST /v1/auth/dev-login): proves identity by login name alone.
    # Never enabled outside dev/test; the app refuses to start otherwise (ADR-007).
    dev_auth: bool = True

    # Syntegra-issued tokens (§8.3, §10.1). Every environment uses the same verifier;
    # only the sign-in method that leads to issuance differs.
    token_issuer: str = "https://api.syntegra.education"  # noqa: S105 - a URL
    token_audience: str = "syntegra-api"  # noqa: S105 - an identifier
    access_token_ttl_seconds: int = Field(default=600, ge=300, le=900)  # 5-15 min (§10.1)
    refresh_token_ttl_seconds: int = 12 * 3600  # idle limit: each rotation extends it
    session_max_seconds: int = 7 * 24 * 3600  # absolute limit: re-authenticate after this
    # ES256 private key (PEM). Required outside dev/test; dev/test generate an ephemeral key.
    token_signing_key_pem: SecretStr | None = None
    # The same key read from a file (a PEM spans lines, which env files cannot carry). Every web
    # worker must sign with one key: with an ephemeral key per worker, a token signed by one is
    # refused by the next, and the browser is signed out at random.
    token_signing_key_file: str | None = None
    # Public keys (PEM) still accepted for verification during key rotation.
    token_verify_keys_pem: list[str] = []

    # Field-level encryption of Restricted data (§8.1, ADR-008). 32-byte keys, base64.
    # Required outside dev/test; dev/test fall back to a fixed, public development key.
    field_kek_b64: SecretStr | None = None
    field_previous_keks_b64: list[str] = []  # still able to decrypt during rotation
    blind_index_key_b64: SecretStr | None = None
    # Messaging (ADR-030): "protected" conversations (pastoral, HR) use a separate key from the
    # institutional one, so reading them needs that key as well. Required outside dev/test.
    message_protected_kek_b64: SecretStr | None = None
    # The separate key for safeguarding content (CEDA §10, §15; ADR-041).
    safeguarding_kek_b64: SecretStr | None = None
    # The separate key for SEND profiles and review notes (CEDA §10, §15; ADR-043).
    send_kek_b64: SecretStr | None = None

    # Public forms (ADR-015). Production needs a real CAPTCHA and email sender.
    # "siteverify" works with Cloudflare Turnstile, hCaptcha and Google reCAPTCHA: all accept a
    # POST of secret + response and return {"success": true|false}.
    captcha_provider: Literal["dev", "siteverify"] = "dev"
    captcha_verify_url: str | None = (
        None  # e.g. https://challenges.cloudflare.com/turnstile/v0/siteverify
    )
    captcha_secret: SecretStr | None = None
    captcha_site_key: str | None = None  # public; handed to the web form
    # The provider's widget script (ADR-054), e.g. https://challenges.cloudflare.com/turnstile/v0/
    # api.js or https://js.hcaptcha.com/1/api.js. Its origin, and only that, is added to the web
    # app's Content-Security-Policy so the widget can load.
    captcha_script_url: str | None = Field(
        default=None, pattern=r"^https://[a-z0-9.-]+/[^\s\"';]*$"
    )
    email_sender: Literal["dev", "ses", "smtp"] = "dev"
    # SMTP (for a test server, e.g. a Gmail account with an app password): host, port 587 with
    # STARTTLS (465: TLS from the start), the account, and its password from the environment
    # (SYNTEGRA_SMTP_PASSWORD), never from a file in the repository. SES remains production's.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    email_from: str = "no-reply@syntegra.education"
    # Amazon SES (ADR-017). The From address (or its domain) must be a verified SES identity in
    # this region. Credentials come from the AWS chain (ECS task role), never from settings.
    ses_region: str | None = None  # default: residency_region (af-south-1, Cape Town)
    ses_configuration_set: str | None = None  # bounce/complaint events and reputation metrics
    # SQS queue that receives the configuration set's events through SNS (ADR-018).
    ses_events_queue_url: str | None = None
    public_base_url: str = "http://localhost:8000"  # links in emails point here
    # Fees (ADR-033). Payers are sent to the gateway's hosted page; only its signed webhook
    # confirms a payment. The secret key comes from Secrets Manager.
    payment_gateway: Literal["dev", "paystack"] = "dev"
    paystack_secret_key: SecretStr | None = None
    paystack_base_url: str = "https://api.paystack.co"
    # Infrastructure telemetry (ADR-040): the operator's pipeline signs its hourly summaries with
    # this shared secret (HMAC-SHA256). Unset, the telemetry endpoint does not exist.
    telemetry_secret: SecretStr | None = None
    # Notifications (ADR-034). SMS through Termii from an NCC-registered sender ID; push through
    # Web Push with a VAPID key (both secrets from Secrets Manager); "none" turns a channel off.
    # Uploads are scanned by ClamAV (clamd) before anyone can download them.
    sms_provider: Literal["dev", "termii", "none"] = "dev"
    termii_api_key: SecretStr | None = None
    termii_base_url: str = "https://api.ng.termii.com"
    sms_sender_id: str | None = None
    push_provider: Literal["dev", "webpush", "none"] = "dev"
    vapid_private_key: SecretStr | None = None  # base64url P-256 private value
    vapid_subject: str | None = None  # mailto: or https: contact for push services
    malware_scanner: Literal["dev", "clamd"] = "dev"
    clamd_host: str | None = None
    clamd_port: int = 3310
    # External examinations (ADR-036). No examination body offers schools an API yet: results
    # come in the body's results file. "auto" is the dev stand-in in dev/test and none elsewhere.
    exam_exchange: Literal["auto", "dev", "none"] = "auto"
    # Certificates (ADR-047): the certificate authority's Ed25519 signing key, a base64url
    # 32-byte seed from Secrets Manager. Unset, dev and test sign with a fixed development key and
    # other environments cannot issue.
    credential_signing_key: SecretStr | None = None
    idempotency_ttl_hours: int = 24

    # Single sign-on (ADR-016). Identity providers are configured per organisation in
    # auth.identity_providers; their client secrets live only here, as a JSON object keyed by
    # each provider's client_secret_ref, e.g. {"ABIA_ENTRA": "..."} (from Secrets Manager).
    oidc_client_secrets: dict[str, SecretStr] = {}
    # Where identity providers send the browser back. Register this exact URL with each one.
    oidc_redirect_uri: str | None = None  # default: public_base_url + /v1/auth/oidc/callback
    authenticator_label: str = "Syntegra Education"  # shown in the authenticator app

    # Document repository (ADR-027). Production: an S3 bucket with versioning and Object Lock,
    # SSE-KMS under the repository key. "local" (dev/test) keeps files in memory, or in
    # document_dir when set.
    document_store: Literal["local", "s3"] = "local"
    document_dir: str | None = None
    document_bucket: str | None = None
    document_kms_key_id: str | None = None  # key id or ARN
    document_max_mb: int = Field(default=50, ge=1, le=500)
    # Production OCR (ADR-053): Amazon Textract. Single images are read synchronously; multi-page
    # PDF and TIFF scans asynchronously from S3 (the document bucket, or ocr_input_bucket when
    # Textract runs in another region). "dev" reads a PDF's text layer and is dev/test only.
    ocr_engine: Literal["dev", "textract", "none"] = "dev"
    ocr_region: str | None = None  # default: residency_region
    ocr_input_bucket: str | None = None  # default: document_bucket (same region only)
    ocr_max_attempts: int = Field(default=5, ge=1, le=20)
    # Run OCR in the request that captured the scan instead of in `syntegra records-worker`.
    # Default: on with the dev engine, off with Textract.
    ocr_inline: bool | None = None
    # Ranked search (ADR-053): OpenSearch (index per tenant) or the database itself ("sql":
    # MySQL FULLTEXT natural-language ranking plus field boosts). Permission trimming is the same.
    search_backend: Literal["sql", "opensearch"] = "sql"
    opensearch_endpoint: str | None = None  # https://vpc-....af-south-1.es.amazonaws.com
    opensearch_region: str | None = None  # default: residency_region; requests are SigV4-signed
    opensearch_index_prefix: str = "syntegra-records"
    # Separator and cover sheets (ADR-053): "qr" reads the QR code from each page image; "dev"
    # reads the code from a PDF's text layer and is dev/test only. "auto": dev in dev/test.
    separator_detector: Literal["auto", "dev", "qr"] = "auto"
    # Time-limited share links for outside parties (ADR-027 §3).
    share_link_max_days: int = Field(default=30, ge=1, le=30)

    # The browser app (ADR-028): built files of web/, served at /app when the folder exists.
    web_dir: str = "web/dist"

    @property
    def redirect_uri(self) -> str:
        return self.oidc_redirect_uri or self.public_base_url.rstrip("/") + "/v1/auth/oidc/callback"

    @property
    def is_mysql(self) -> bool:
        return self.database_url.startswith("mysql")


@lru_cache
def get_settings() -> Settings:
    return Settings()
