"""ASGI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

import syntegra.academic.models
import syntegra.assessment.models
import syntegra.attendance.models
import syntegra.billing.models
import syntegra.governance.models
import syntegra.hr.models
import syntegra.iam.models
import syntegra.institutions.models
import syntegra.learners.models
import syntegra.mdm.models
import syntegra.messaging.models
import syntegra.records.models  # noqa: F401
from syntegra.iam.oidc import OidcClient
from syntegra.iam.sso import SsoConfig
from syntegra.platform.blobstore import build_blob_store
from syntegra.platform.captcha import build_captcha
from syntegra.platform.crypto import (
    build_field_crypto,
    build_protected_cipher,
    build_safeguarding_cipher,
    build_send_cipher,
)
from syntegra.platform.db import make_engine, make_sessionmaker
from syntegra.platform.email import build_sender
from syntegra.platform.exam_exchange import build_exchange
from syntegra.platform.identity import build_identity
from syntegra.platform.ocr import build_ocr, ocr_inline
from syntegra.platform.payments import build_gateway
from syntegra.platform.push import build_push_sender
from syntegra.platform.scanning import build_scanner
from syntegra.platform.search_index import build_search_index
from syntegra.platform.settings import Settings, get_settings
from syntegra.platform.sms import build_sms_sender
from syntegra.records.separators import build_detector
from syntegra.web import problems
from syntegra.web.auth import build_keys, token_policy
from syntegra.web.headers import SecurityHeaders
from syntegra.web.ratelimit import RateLimiter, UploadSizeLimit
from syntegra.web.routers import (
    academic,
    access,
    addresses,
    admissions,
    applicant_portal,
    army,
    assessment,
    attendance,
    attendance_smis,
    auth,
    billing,
    catalogue,
    certificates,
    compliance,
    curriculum,
    daybook,
    defence,
    development,
    education_bodies,
    entrance,
    external_exams,
    finance,
    governance,
    health,
    iam,
    inclusion,
    infrastructure,
    inspection,
    institutions,
    learners,
    lms,
    messaging,
    monitoring,
    notifications,
    payments,
    persons,
    portal,
    private_schools,
    providers,
    records,
    records_capture,
    reissue,
    safeguarding,
    school_setup,
    spa,
    staff,
    wellbeing,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    if settings.env in ("staging", "prod") and settings.dev_auth:
        raise RuntimeError("dev login must be disabled outside dev/test (SYNTEGRA_DEV_AUTH=false)")
    if settings.env in ("staging", "prod") and settings.sql_echo:
        # Echo logs every statement with its bound values: codes, tokens, bank details.
        raise RuntimeError("SQL echo must be off outside dev/test (SYNTEGRA_SQL_ECHO=false)")
    keys = build_keys(settings)  # refuses to start without a real key outside dev/test
    field_crypto = build_field_crypto(
        env=settings.env,
        kek_b64=settings.field_kek_b64.get_secret_value() if settings.field_kek_b64 else None,
        previous_keks_b64=settings.field_previous_keks_b64,
        blind_index_key_b64=settings.blind_index_key_b64.get_secret_value()
        if settings.blind_index_key_b64
        else None,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(settings.database_url, echo=settings.sql_echo)
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="Syntegra Education OS API",
        version="0.1.0",
        summary="Phase 0 foundations: governance, tenancy, IAM, audit, policy (CEDA EdTech-003).",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.token_policy = token_policy(settings, keys)
    app.state.field_crypto = field_crypto
    app.state.protected_cipher = build_protected_cipher(
        env=settings.env,
        kek_b64=(
            settings.message_protected_kek_b64.get_secret_value()
            if settings.message_protected_kek_b64
            else None
        ),
    )
    app.state.safeguarding_cipher = build_safeguarding_cipher(
        env=settings.env,
        kek_b64=(
            settings.safeguarding_kek_b64.get_secret_value()
            if settings.safeguarding_kek_b64
            else None
        ),
    )
    app.state.send_cipher = build_send_cipher(
        env=settings.env,
        kek_b64=settings.send_kek_b64.get_secret_value() if settings.send_kek_b64 else None,
    )
    app.state.rate_limiter = RateLimiter()  # public endpoints, per instance (ADR-054)
    app.state.captcha = build_captcha(settings)  # refuses the dev stand-in outside dev/test
    app.state.identity = build_identity(settings)  # NIN and BVN checks (ADR-058)
    app.state.email_sender = build_sender(settings)
    app.state.document_store = build_blob_store(settings)  # refuses local outside dev/test
    app.state.payment_gateway = build_gateway(settings)  # refuses the dev gateway outside dev/test
    # Notifications and scanning (ADR-034): each refuses its dev stand-in outside dev/test.
    app.state.scanner = build_scanner(settings)
    app.state.push_sender = build_push_sender(settings)
    app.state.sms_sender = build_sms_sender(settings)
    app.state.exam_exchange = build_exchange(settings)
    # Records, complete (ADR-053): OCR, ranked search, separator sheets. Each refuses its dev
    # stand-in outside dev/test.
    app.state.ocr = build_ocr(settings)
    app.state.ocr_inline = ocr_inline(settings, app.state.ocr)
    app.state.search_index = build_search_index(settings)
    app.state.detector = build_detector(settings)
    app.state.sso = SsoConfig(
        client=OidcClient(),
        cipher=field_crypto.cipher,
        redirect_uri=settings.redirect_uri,
        client_secrets={k: v.get_secret_value() for k, v in settings.oidc_client_secrets.items()},
        authenticator_label=settings.authenticator_label,
    )
    problems.install(app)
    app.add_middleware(UploadSizeLimit)  # providers portal uploads (ADR-054)
    app.add_middleware(SecurityHeaders)  # outermost, so refusals carry the headers too (ADR-062)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(auth.jwks_router)
    app.include_router(auth.sso_router)
    if settings.dev_auth and settings.env in ("dev", "test"):
        app.include_router(auth.dev_router)
    app.include_router(governance.router)
    app.include_router(iam.router)
    app.include_router(persons.router)
    app.include_router(institutions.router)
    app.include_router(education_bodies.router)
    app.include_router(addresses.router)
    app.include_router(staff.router)
    app.include_router(development.router)
    app.include_router(records.router)
    app.include_router(records_capture.router)
    app.include_router(records_capture.public)
    app.include_router(academic.router)
    # The admissions pipeline (ADR-063) before learners: its /applications/{id}/interviews and
    # /criteria must not be taken for learners' /applications/{id}/{action}.
    app.include_router(applicant_portal.public)
    app.include_router(applicant_portal.staff)
    app.include_router(applicant_portal.files)
    app.include_router(admissions.router)
    app.include_router(admissions.public)
    app.include_router(learners.router)
    app.include_router(learners.public)
    app.include_router(messaging.router)
    app.include_router(notifications.router)
    app.include_router(monitoring.router)
    app.include_router(attendance.router)
    app.include_router(attendance_smis.router)  # attendance, complete (ADR-064)
    app.include_router(external_exams.router)
    app.include_router(assessment.router)
    app.include_router(curriculum.router)
    app.include_router(catalogue.router)
    app.include_router(finance.router)
    app.include_router(daybook.router)
    app.include_router(portal.router)
    app.include_router(infrastructure.router)
    app.include_router(infrastructure.telemetry)
    app.include_router(inspection.router)
    app.include_router(safeguarding.router)
    app.include_router(school_setup.router)
    app.include_router(school_setup.integration)
    app.include_router(wellbeing.router)
    app.include_router(inclusion.router)
    app.include_router(entrance.router)
    app.include_router(entrance.kiosk)
    app.include_router(certificates.public)
    app.include_router(certificates.router)
    app.include_router(defence.router)
    app.include_router(army.router)
    app.include_router(lms.router)
    app.include_router(compliance.router)
    app.include_router(billing.router)
    app.include_router(billing.webhooks)
    app.include_router(payments.router)  # channels, accounts, deposits (ADR-055)
    app.include_router(payments.webhooks)
    if (Path(settings.web_dir) / "index.html").is_file():
        app.include_router(spa.build_router(Path(settings.web_dir), settings.captcha_script_url))
    app.include_router(private_schools.public)
    app.include_router(private_schools.router)
    app.include_router(private_schools.provider_register)
    # The private education providers portal (ADR-054).
    app.include_router(providers.public)
    app.include_router(providers.sign_in)
    app.include_router(providers.portal)
    app.include_router(access.router)
    app.include_router(reissue.public)
    app.include_router(reissue.staff)
    return app


app = create_app
