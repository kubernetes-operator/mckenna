"""FastAPI app for the v0.3 endpoints (docs/03 §v0.3 확장).

Admin endpoints: RBAC enforced server-side + audit_logs. Recipient data is admin-only.
Public endpoints: lifecycle search/CSV and unsubscribe; no recipient or secret data.
"""
from __future__ import annotations

import os
import uuid
from datetime import date
from typing import Iterator, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi import Path as Path_
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from .. import branding as br
from ..config import Settings
from ..db.models import (AuditLog, JobRun, MailCampaign, MailOutbox, Publication, Recipient, RecipientGroup,
                         RecipientGroupMembership)
from ..lifecycle import history as lh
from ..lifecycle import manual as lm
from ..lifecycle import official as lo
from ..versions import releases as vr
from .. import dashboard as dash
from ..security import advisories as sec
from ..compat import kubespray as ksp
from ..reports import studio as rs
from ..reports import images as ci
from .. import portal
from .. import ops
from .. import notify
from ..news import hn
from ..ai import gateway as ai
from .. import sources as srcs
from ..mail import outbox as ob
from ..mail import recipients as rc
from ..mail import sendmail_check as smc
from ..mail.message import MailValidationError, RenderedMail, build_message, normalize_email
from ..mail.transports import MockTransport, RealMailNotAllowed, build_transport
from .. import auth_file as af
from .auth import Principal, current_principal, require, session_principal
from .ratelimit import ClientIpResolver, RateLimitMiddleware, SlidingWindowLimiter

MAX_UPLOAD = br.MAX_LOGO_BYTES + 1


class BrandingPatch(BaseModel):
    company_name: str | None = Field(default=None, max_length=br.MAX_COMPANY_NAME * 2)
    clear_company_name: bool = False
    clear_logo: bool = False
    show_on_portal: bool | None = None


class MailSettingsPatch(BaseModel):
    transport: Literal["mock", "smtp_relay", "sendmail"] | None = None
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    tls_mode: Literal["starttls", "implicit"] | None = None
    sender_name: str | None = Field(default=None, max_length=120)
    sender_address: str | None = None
    reply_to: str | None = None
    secret_ref: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9_./-]*$")
    sendmail_path: str | None = Field(default=None, max_length=255)
    attach_pdf: bool | None = None
    logo_mode: Literal["cid", "url", "none"] | None = None
    rate_per_minute: int | None = Field(default=None, ge=1, le=6000)
    max_attempts: int | None = Field(default=None, ge=1, le=20)
    enabled: bool | None = None
    auto_send: bool | None = None


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=af.MAX_PASSWORD)


class TestMail(BaseModel):
    to: str


class RecipientIn(BaseModel):
    email: str
    display_name: str | None = Field(default=None, max_length=120)
    consent: Literal["pending", "subscribed"] = "pending"
    groups: list[str] = []


class GroupIn(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9-]{1,64}$")
    name: str = Field(max_length=120)
    kind: Literal["weekly", "security", "test"]


class CampaignIn(BaseModel):
    publication_id: uuid.UUID
    group: str
    mode: Literal["test", "production"]
    idempotency_key: str = Field(min_length=8, max_length=128)


class ApproveIn(BaseModel):
    confirmed_count: int = Field(ge=0)


class RetryIn(BaseModel):
    confirm_unknown: bool = False


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


class ManualLifecycleIn(BaseModel):
    product: str = Field(min_length=1, max_length=64)
    branch: str = Field(min_length=1, max_length=32)
    phase: Literal["general", "security", "extended", "eol", "eos"]
    end_date: date
    precision: Literal["day", "month"] = "day"
    evidence_url: str = Field(min_length=8, max_length=2048)
    verified_on: date
    edition: str | None = Field(default=None, max_length=64)
    support_conditions: str | None = Field(default=None, max_length=200)


StatusQ = Literal["all", "active", "expired", "unknown"]


class LifecycleApproveIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)


class LifecycleUnpublishIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    reason: str | None = Field(default=None, max_length=200)


class SourceTestIn(BaseModel):
    key: str = Field(min_length=3, max_length=80)


class CompatActionIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    note: str | None = Field(default=None, max_length=200)


class ReportCreateIn(BaseModel):
    kind: Literal["weekly", "security"]
    advisory_ids: list[uuid.UUID] = Field(default=[], max_length=20)


class ReportSaveIn(BaseModel):
    base_revision_no: int = Field(ge=1)
    edits: dict
    note: str | None = Field(default=None, max_length=200)


class AiSuggestIn(BaseModel):
    block_key: str = Field(min_length=1, max_length=32, pattern=r"^[a-z_]+$")


class RevisionIn(BaseModel):
    revision_no: int = Field(ge=1)


class WatchIn(BaseModel):
    enabled: bool


class VersionIdsIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)


class JobIn(BaseModel):
    type: Literal["lifecycle_backfill", "versions_collect", "security_collect", "kubespray_collect", "news_collect"]
    idempotency_key: str = Field(min_length=8, max_length=128)
    mode: Literal["initial", "incremental", "manual"] = "manual"
    products: list[str] = []
    range_start: date | None = None
    range_end: date | None = None


def create_app(engine: Engine | None = None, *, settings: Settings | None = None, store: br.ObjectStore | None = None,
               lifecycle_adapters: list | None = None, today=None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine or create_engine(settings.database_url)
    app = FastAPI(title="Makenna API (v0.3 subset)", version="0.3.0")
    app.state.token_verifier = None  # optional bearer verifier (tests); no bypass
    app.state.user_store = af.UserStore(settings.users_file or None)
    _sess_secret = os.environ.get(settings.session_secret_ref, "").encode()
    app.state.session_codec = (af.SessionCodec(_sess_secret, settings.session_ttl_seconds)
                               if len(_sess_secret) >= af.MIN_SECRET_BYTES else None)
    app.state.login_throttle = af.LoginThrottle()
    client_ip = ClientIpResolver(settings.trusted_proxies)
    app.state.client_ip = client_ip
    app.add_middleware(RateLimitMiddleware, limiter=SlidingWindowLimiter(settings.api_rate_per_minute),
                       resolver=client_ip)
    app.state.store = store or (br.FileObjectStore(settings.object_dir) if settings.object_dir
                                else br.InMemoryObjectStore())
    app.state.lifecycle_adapters = lifecycle_adapters or []  # injected (tests); otherwise official sources
    app.state.lifecycle_sources = lo.parse_enabled(settings.lifecycle_sources)  # fail fast on typos
    app.state.lifecycle_fetch = lo.fetch_official
    app.state.versions_fetch = vr.fetch_github
    app.state.news_fetch = hn.fetch
    app.state.kubespray_fetch = {"api": vr.fetch_github, "raw": ksp.fetch_raw}
    app.state.security_fetch = {"k8s": lo.fetch_official, "gh": vr.fetch_github, "kev": sec.fetch_kev}
    app.state.settings = settings
    _today = today or (lambda: date.today())

    def db() -> Iterator[Session]:
        with Session(engine) as s:
            try:
                yield s
                s.commit()
            except Exception:
                s.rollback()
                raise

    def audit(s: Session, p: Principal, action: str, target: str, meta: dict | None = None) -> None:
        s.add(AuditLog(actor=p.subject, action=action, target=target, meta=meta or {}))

    def bad(exc: Exception, code: int = 422):
        raise HTTPException(code, str(exc)) from exc

    # ------------------------------------------------------------------ branding
    def branding_view(s: Session) -> dict:
        cur = br.current_revision(s)
        st = br._settings(s)
        return {"revision_id": str(cur.id) if cur else None, "company_name": cur.company_name if cur else None,
                "has_logo": bool(cur and cur.logo_object_key), "logo_sha256": cur.logo_sha256 if cur else None,
                "logo_width": cur.logo_width if cur else None, "logo_height": cur.logo_height if cur else None,
                "show_on_portal": st.show_on_portal, "uses_default_header": cur is None}

    @app.get("/api/v1/admin/branding")
    def get_branding(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return branding_view(s)

    @app.patch("/api/v1/admin/branding")
    def patch_branding(body: BrandingPatch, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        kw = {}
        if body.clear_company_name:
            kw["company_name"] = None
        elif body.company_name is not None:
            kw["company_name"] = body.company_name
        if body.clear_logo:
            kw["logo_bytes"] = None
        try:
            br.update_branding(s, app.state.store, p.subject, **kw)
        except br.BrandingError as exc:
            bad(exc)
        if body.show_on_portal is not None:
            br._settings(s).show_on_portal = body.show_on_portal
        audit(s, p, "branding.update", "branding", {"fields": sorted(k for k in body.model_dump(exclude_unset=True))})
        return branding_view(s)

    @app.post("/api/v1/admin/branding/logo")
    async def upload_logo(file: UploadFile = File(...), s: Session = Depends(db),
                          p: Principal = Depends(require("admin"))):
        data = await file.read(MAX_UPLOAD + 1)
        try:
            br.update_branding(s, app.state.store, p.subject, logo_bytes=data)
        except br.BrandingError as exc:
            bad(exc, 413 if len(data) > br.MAX_LOGO_BYTES else 422)
        audit(s, p, "branding.logo", "branding", {"bytes": len(data)})
        return branding_view(s)

    @app.get("/api/v1/admin/branding/logo")
    def get_logo(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        cur = br.current_revision(s)
        if cur is None or not cur.logo_object_key:
            raise HTTPException(404, "no logo")
        return Response(app.state.store.get(cur.logo_object_key), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'"})

    # ------------------------------------------------------------------ mail settings
    def mail_view(s: Session) -> dict:
        m = ob.mail_settings(s)
        return {"enabled": m.enabled, "auto_send": m.auto_send, "transport": m.transport, "host": m.host,
                "port": m.port, "tls_mode": m.tls_mode, "sender_name": m.sender_name,
                "sender_address": m.sender_address, "reply_to": m.reply_to, "secret_ref": m.secret_ref,
                "sendmail_path": m.sendmail_path, "attach_pdf": m.attach_pdf, "logo_mode": m.logo_mode,
                "rate_per_minute": m.rate_per_minute, "max_attempts": m.max_attempts,
                "sendmail_allowed_paths": list(smc.allowed_paths(settings.sendmail_path)),
                "env_mail_enabled": settings.mail_enabled, "real_delivery_possible":
                    bool(settings.mail_enabled and m.enabled and m.transport != "mock")}

    @app.get("/api/v1/admin/mail/settings")
    def get_mail(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        return mail_view(s)

    @app.patch("/api/v1/admin/mail/settings")
    def patch_mail(body: MailSettingsPatch, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        m = ob.mail_settings(s)
        data = body.model_dump(exclude_unset=True)
        try:
            for f in ("sender_address", "reply_to"):
                if data.get(f):
                    data[f] = normalize_email(data[f])
            for f in ("host", "sender_name"):
                if data.get(f) and any(c in data[f] for c in "\r\n\x00"):
                    raise MailValidationError(f"{f}: invalid characters")
        except MailValidationError as exc:
            bad(exc)
        if "sendmail_path" in data and not smc.is_allowed(data["sendmail_path"], settings.sendmail_path):
            bad(ValueError(f"sendmail_path must be one of {list(smc.allowed_paths(settings.sendmail_path))} "
                           "(operator sets SENDMAIL_PATH)"))
        if data.get("auto_send"):
            bad(ValueError("auto send stays OFF until operations approval (docs/08)"), 409)
        for k, v in data.items():
            setattr(m, k, v)
        audit(s, p, "mail.settings.update", "mail_settings", {"fields": sorted(data)})  # values not logged
        return mail_view(s)

    @app.get("/api/v1/admin/mail/sendmail/check")
    def sendmail_check(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        """Inspect the configured sendmail binary on disk. Never executes it and never sends mail."""
        m = ob.mail_settings(s)
        r = smc.check_sendmail(m.sendmail_path or "", settings.sendmail_path).as_dict()
        r["real_delivery_gates"] = {"env MAIL_ENABLED": settings.mail_enabled, "settings.enabled": m.enabled,
                                    "transport=sendmail": m.transport == "sendmail"}
        return r

    @app.post("/api/v1/admin/mail/test")
    def test_mail(body: TestMail, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        """Test message. Mock unless every real-mail gate is open; real send additionally needs
        MAKENNA_ALLOW_REAL_MAIL=1 (explicit, out-of-band operator approval)."""
        m = ob.mail_settings(s)
        try:
            to = normalize_email(body.to)
            sender = m.sender_address or "newsletter@example.invalid"
            msg = build_message(sender_name=m.sender_name, sender_address=sender, reply_to=m.reply_to, to=to,
                                message_id=f"<test-{uuid.uuid4().hex}@{sender.split('@')[1]}>",
                                mail=RenderedMail("[TEST] Playce Tech Intelligence", "<p>테스트 메일</p>", "테스트 메일"),
                                unsubscribe_url=None)
        except MailValidationError as exc:
            bad(exc)
        if m.transport == "mock":
            transport = MockTransport()
        else:
            if not settings.allow_real_mail:
                bad(RealMailNotAllowed("real test mail requires operator approval (MAKENNA_ALLOW_REAL_MAIL)"), 409)
            try:
                transport = build_transport(m, settings, campaign_approved=True)
            except RealMailNotAllowed as exc:
                bad(exc, 409)
        res = transport.send(msg, sender, to)
        audit(s, p, "mail.test", "mail_settings", {"transport": transport.name, "outcome": res.outcome})
        return {"transport": transport.name, "real": transport.is_real, "outcome": res.outcome, "error": res.error}

    # ------------------------------------------------------------------ recipients / groups
    def group_by_slug(s: Session, slug: str) -> RecipientGroup:
        g = s.scalar(select(RecipientGroup).where(RecipientGroup.slug == slug))
        if g is None:
            raise HTTPException(404, f"group {slug} not found")
        return g

    @app.get("/api/v1/admin/mail/groups")
    def list_groups(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        out = []
        for g in s.scalars(select(RecipientGroup).order_by(RecipientGroup.slug)):
            members = rc.deliverable_members(s, g)
            out.append({"slug": g.slug, "name": g.name, "kind": g.kind, "members": len(members),
                        "subscribed": sum(r.consent_status == "subscribed" for r in members)})
        return out

    @app.post("/api/v1/admin/mail/groups", status_code=201)
    def create_group(body: GroupIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        g = rc.get_or_create_group(s, body.slug, body.name, body.kind)
        audit(s, p, "mail.group.create", f"group:{g.slug}")
        return {"slug": g.slug, "name": g.name, "kind": g.kind}

    @app.get("/api/v1/admin/mail/recipients")
    def list_recipients(group: str | None = None, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        rows = rc.deliverable_members(s, group_by_slug(s, group)) if group else \
            list(s.scalars(select(Recipient).order_by(Recipient.email)))
        return [{"id": str(r.id), "email": r.email, "display_name": r.display_name, "consent": r.consent_status,
                 "suppressed": rc.is_suppressed(s, r.email)} for r in rows]

    @app.post("/api/v1/admin/mail/recipients", status_code=201)
    def add_recipient(body: RecipientIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        try:
            r, created = rc.upsert_recipient(s, body.email, display_name=body.display_name, consent=body.consent)
        except MailValidationError as exc:
            bad(exc)
        for slug in body.groups:
            rc.add_member(s, group_by_slug(s, slug), r)
        audit(s, p, "mail.recipient.add", f"recipient:{r.id}")
        return {"id": str(r.id), "email": r.email, "created": created}

    @app.post("/api/v1/admin/mail/recipients/import")
    async def import_recipients(group: str, consent: Literal["pending", "subscribed"] = "pending",
                                file: UploadFile = File(...), s: Session = Depends(db),
                                p: Principal = Depends(require("admin"))):
        data = await file.read(rc.MAX_CSV_BYTES + 1)
        try:
            rep = rc.import_csv(s, data, group_by_slug(s, group), consent=consent)
        except (MailValidationError, UnicodeDecodeError) as exc:
            bad(exc)
        audit(s, p, "mail.recipient.import", f"group:{group}", {"added": rep.added, "invalid": len(rep.invalid)})
        return {"added": rep.added, "existing": rep.existing, "duplicates_in_file": rep.duplicates_in_file,
                "invalid": [{"line": ln, "reason": why} for ln, why in rep.invalid]}

    @app.delete("/api/v1/admin/mail/groups/{slug}/members/{recipient_id}", status_code=204)
    def remove_member(slug: str, recipient_id: uuid.UUID, s: Session = Depends(db),
                      p: Principal = Depends(require("admin"))):
        g = group_by_slug(s, slug)
        m = s.get(RecipientGroupMembership, (g.id, recipient_id))
        if m is not None:
            s.delete(m)
            audit(s, p, "mail.group.remove_member", f"group:{slug}", {"recipient": str(recipient_id)})
        return Response(status_code=204)

    @app.post("/api/v1/admin/mail/recipients/{recipient_id}/unsubscribe")
    def admin_unsubscribe(recipient_id: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        r = s.get(Recipient, recipient_id)
        if r is None:
            raise HTTPException(404, "not found")
        rc.suppress(s, r.email, "unsubscribe")  # also blocks already-queued outbox rows
        audit(s, p, "mail.recipient.unsubscribe", f"recipient:{r.id}")  # address not logged
        return {"id": str(r.id), "consent": r.consent_status, "suppressed": True}

    @app.get("/api/v1/admin/mail/queue")
    def mail_queue(s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        return ob.queue_metrics(s)

    # ------------------------------------------------------------------ campaigns
    def campaign_view(s: Session, c: MailCampaign, detail: bool = False) -> dict:
        v = next(h for h in ob.campaign_history(s) if h["id"] == str(c.id))
        if detail:
            v["outbox"] = [{"id": str(o.id), "email": o.recipient_email, "status": o.status, "attempts": o.attempts,
                            "last_error": o.last_error, "next_attempt_at": o.next_attempt_at.isoformat()
                            if o.next_attempt_at else None}
                           for o in s.scalars(select(MailOutbox).where(MailOutbox.campaign_id == c.id)
                                              .order_by(MailOutbox.recipient_email))]
        return v

    @app.get("/api/v1/admin/mail/campaigns")
    def list_campaigns(s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        return ob.campaign_history(s)

    @app.post("/api/v1/admin/mail/campaigns", status_code=201)
    def create_campaign(body: CampaignIn, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        pub = s.get(Publication, body.publication_id)
        if pub is None:
            raise HTTPException(404, "publication not found")
        try:
            c = ob.create_campaign(s, publication=pub, group=group_by_slug(s, body.group), mode=body.mode,
                                   requested_by=p.subject, idempotency_key=body.idempotency_key)
        except ob.CampaignError as exc:
            bad(exc, 409)
        audit(s, p, "mail.campaign.request", f"campaign:{c.id}", {"mode": c.mode, "expected": c.expected_count})
        return campaign_view(s, c)

    @app.get("/api/v1/admin/mail/campaigns/{cid}")
    def get_campaign(cid: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        c = s.get(MailCampaign, cid)
        if c is None:
            raise HTTPException(404, "campaign not found")
        return campaign_view(s, c, detail=True)

    @app.post("/api/v1/admin/mail/campaigns/{cid}/approve")
    def approve(cid: uuid.UUID, body: ApproveIn, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        c = s.get(MailCampaign, cid)
        if c is None:
            raise HTTPException(404, "campaign not found")
        m = ob.mail_settings(s)
        if c.mode == "production" and m.transport != "mock" and not (settings.mail_enabled and m.enabled):
            bad(RealMailNotAllowed("real delivery disabled; enable MAIL_ENABLED and mail settings first"), 409)
        domain = (m.sender_address or "newsletter@example.invalid").split("@")[1]
        try:
            n = ob.approve_and_enqueue(s, c, approver=p.subject, confirmed_count=body.confirmed_count,
                                       sender_domain=domain)
        except ob.CampaignError as exc:
            bad(exc, 409)
        audit(s, p, "mail.campaign.approve", f"campaign:{c.id}", {"queued": n})
        return campaign_view(s, c)

    @app.post("/api/v1/admin/mail/outbox/{oid}/retry")
    def retry(oid: uuid.UUID, body: RetryIn, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        try:
            o = ob.retry_failed(s, oid, actor=p.subject, confirm_unknown=body.confirm_unknown)
        except ob.CampaignError as exc:
            bad(exc, 409)
        audit(s, p, "mail.outbox.retry", f"outbox:{o.id}", {"confirm_unknown": body.confirm_unknown})
        return {"id": str(o.id), "status": o.status}

    # ------------------------------------------------------------------ lifecycle: manual entry
    @app.get("/api/v1/admin/lifecycle/manual")
    def manual_meta(p: Principal = Depends(require("admin"))):
        return {"products": lm.meta()}

    @app.post("/api/v1/admin/lifecycle/manual")
    def manual_entry(body: ManualLifecycleIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        if body.product not in lm.CHECK_PAGES:
            bad(lh.LifecycleError("unknown product"))
        try:
            result, rec = lm.enter(s, lm.ManualEntry(**body.model_dump()), actor=p.subject, today=_today())
        except lh.LifecycleError as exc:
            bad(exc)
        audit(s, p, "lifecycle.manual_entry", f"lifecycle:{rec.id}",
              {"product": body.product, "branch": rec.branch, "phase": rec.phase, "result": result})
        return {"result": result, "id": str(rec.id), "approval": "approved" if rec.approved_at else "pending",
                "branch": rec.branch, "phase": rec.phase,
                "end_date": rec.end_date.isoformat(), "precision": rec.precision, "date_kind": rec.date_kind,
                "verified_at": rec.verified_at.isoformat() if rec.verified_at else None,
                "source_url": rec.evidence_url}

    # ------------------------------------------------------------------ jobs: lifecycle backfill
    @app.get("/api/v1/admin/jobs")
    def list_jobs(limit: int = Query(default=20, ge=1, le=100), s: Session = Depends(db),
                  p: Principal = Depends(require("admin"))):
        """작업 관리: collection targets, the periodic schedule and recent runs (manual + scheduled)."""
        others = [vr.run_view(r) for r in s.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(limit))]
        runs = sorted(lh.recent_runs(s, limit) + others, key=lambda r: r["started_at"] or "", reverse=True)[:limit]
        last_sched = next((r for r in runs if r["trigger"] == "scheduled"), None)
        return {"sources": app.state.lifecycle_sources, "schedule": settings.collect_schedule or None,
                "jobs": [{"type": "lifecycle_backfill", "label": "EOS (공식 수명주기)", "targets": app.state.lifecycle_sources},
                         {"type": "versions_collect", "label": "버전 (공식 GitHub 릴리스)", "targets": list(vr.CATALOG)},
                         {"type": "security_collect", "label": "보안 권고 (공식 권고·CISA KEV)",
                          "targets": ["kubernetes", *sec.GHSA_PROJECTS]},
                         {"type": "kubespray_collect", "label": "Kubespray 호환성 (태그별 기본값)",
                          "targets": [f"최근 {ksp.TAGS_SHOWN}개 릴리스"]},
                         {"type": "news_collect", "label": "기술 뉴스 (Hacker News 상위, 토픽 참고)",
                          "targets": ["hacker-news"]}],
                "security_watch": sec.watch_state(s),
                "last_scheduled": last_sched, "runs": runs}

    @app.post("/api/v1/admin/jobs", status_code=202)
    def create_job(body: JobIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        if body.type == "news_collect":
            run = hn.collect(s, fetch_=app.state.news_fetch, trigger="manual", triggered_by=p.subject,
                             idempotency_key=body.idempotency_key)
            audit(s, p, "job.news_collect", f"job:{run.id}", {"status": run.status})
            v = vr.run_view(run)
            return {"job_id": v["id"], "type": body.type, "status": v["status"], "added": v["added"],
                    "revised": 0, "unchanged": v["unchanged"], "products": v["products"]}
        if body.type == "kubespray_collect":
            fx = app.state.kubespray_fetch
            run = ksp.collect(s, fetch_api=fx["api"], fetch=fx["raw"], trigger="manual", triggered_by=p.subject,
                              idempotency_key=body.idempotency_key)
            audit(s, p, "job.kubespray_collect", f"job:{run.id}", {"status": run.status})
            v = vr.run_view(run)
            return {"job_id": v["id"], "type": body.type, "status": v["status"], "added": v["added"],
                    "revised": 0, "unchanged": v["unchanged"], "products": v["products"]}
        if body.type == "security_collect":
            fx = app.state.security_fetch
            try:
                run = sec.collect(s, fetch_k8s=fx["k8s"], fetch_gh=fx["gh"], fetch_kev_=fx["kev"], projects=body.products,
                                  trigger="manual", triggered_by=p.subject, idempotency_key=body.idempotency_key)
            except ValueError as exc:
                bad(exc)
            notify.from_security_run(s, run)
            audit(s, p, "job.security_collect", f"job:{run.id}", {"status": run.status})
            v = vr.run_view(run)
            return {"job_id": v["id"], "type": body.type, "status": v["status"], "added": v["added"],
                    "revised": v["revised"], "unchanged": v["unchanged"], "products": v["products"]}
        if body.type == "versions_collect":
            try:
                run = vr.collect(s, products=body.products, fetch=app.state.versions_fetch, trigger="manual",
                                 triggered_by=p.subject, idempotency_key=body.idempotency_key)
            except ValueError as exc:
                bad(exc)
            audit(s, p, "job.versions_collect", f"job:{run.id}", {"status": run.status})
            v = vr.run_view(run)
            return {"job_id": v["id"], "type": body.type, "status": v["status"], "added": v["added"],
                    "revised": 0, "unchanged": v["unchanged"], "products": v["products"]}
        try:
            adapters = app.state.lifecycle_adapters or lo.build_adapters(
                s, app.state.lifecycle_sources, app.state.store, app.state.lifecycle_fetch, body.products)
            # empty selection = the enabled official EOS sources (not every product in the catalog)
            targets = body.products or ([] if app.state.lifecycle_adapters else app.state.lifecycle_sources)
            run = lh.run_backfill(s, adapters=adapters, products=targets, today=_today(),
                                  mode=body.mode, triggered_by=p.subject, idempotency_key=body.idempotency_key,
                                  years=settings.eos_history_years, range_start=body.range_start,
                                  range_end=body.range_end)
        except lh.LifecycleError as exc:
            bad(exc)
        audit(s, p, "job.lifecycle_backfill", f"backfill:{run.id}", {"status": run.status})
        return {"job_id": str(run.id), "type": "lifecycle_backfill", "status": run.status,
                "range": [run.range_start.isoformat(), run.range_end.isoformat()],
                "added": run.records_added, "revised": run.records_revised, "unchanged": run.records_unchanged,
                "coverage": run.source_coverage, "gaps": run.gaps}

    # ------------------------------------------------------------------ lifecycle search (public + admin)
    def _lifecycle(s: Session, *, published_only: bool, status, end_from, end_to, product, phase, q, format):
        def run(query: lh.LifecycleQuery) -> list[dict]:
            return lh.search(s, query, today=_today(), years=settings.eos_history_years)
        try:
            rows = run(lh.LifecycleQuery(status=status, end_from=end_from, end_to=end_to, products=tuple(product),
                                         phases=tuple(phase), q=q, published_only=published_only))
        except lh.LifecycleError as exc:
            bad(exc)
        for r in rows:
            r.pop("superseded", None)
        if format == "csv":
            return Response(lh.to_csv(rows), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="lifecycle.csv"'})
        start, end = lh.default_window(_today(), settings.eos_history_years)
        all_rows = run(lh.LifecycleQuery(status="all", published_only=published_only))
        return {"default_window": [start.isoformat(), end.isoformat()], "count": len(rows), "items": rows,
                "summary": lh.summarize(all_rows),
                "notice": "공식 근거가 확인되지 않은 날짜는 Unknown으로 표시합니다. 과거 5년 전체 확보를 보장하지 않습니다."}

    @app.get("/api/v1/admin/lifecycle")
    def admin_lifecycle(status: StatusQ = "all", end_from: date | None = None, end_to: date | None = None,
                        product: list[str] = Query(default=[]), phase: list[str] = Query(default=[]),
                        q: str | None = Query(default=None, max_length=64),
                        format: Literal["json", "csv"] = "json", s: Session = Depends(db),
                        p: Principal = Depends(require("admin"))):
        """Current revisions with approval state (승인됨 / 승인 대기) for the admin EOS screen."""
        return _lifecycle(s, published_only=False, status=status, end_from=end_from, end_to=end_to,
                          product=product, phase=phase, q=q, format=format)

    @app.post("/api/v1/admin/lifecycle/approve")
    def approve_lifecycle(body: LifecycleApproveIn, s: Session = Depends(db),
                          p: Principal = Depends(require("admin"))):
        res = lh.approve(s, body.ids, actor=p.subject)
        audit(s, p, "lifecycle.approve", "lifecycle:approve",
              {"approved": res["approved"], "refused": res["refused"]})
        return {k: len(v) for k, v in res.items()} | {"refused_ids": res["refused"]}

    @app.post("/api/v1/admin/lifecycle/unpublish")
    def unpublish_lifecycle(body: LifecycleUnpublishIn, s: Session = Depends(db),
                            p: Principal = Depends(require("admin"))):
        """공개 취소: the key disappears from the public page/API/CSV until approved again."""
        res = lh.unpublish(s, body.ids, actor=p.subject)
        audit(s, p, "lifecycle.unpublish", "lifecycle:unpublish",
              {"unpublished": res["unpublished"], "not_public": res["not_public"], "refused": res["refused"],
               "reason": (body.reason or "").strip()[:200] or None})
        return {k: len(v) for k, v in res.items()}

    # ------------------------------------------------------------------ dashboard / sources
    @app.get("/api/v1/admin/dashboard")
    def admin_dashboard(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        return dash.view(s, _today())

    @app.get("/api/v1/admin/notifications")
    def list_notifications(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return {"items": notify.unread(s)}

    @app.post("/api/v1/admin/notifications/read")
    def read_notifications(body: VersionIdsIn, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return {"read": notify.mark_read(s, body.ids, p.subject)}

    @app.get("/api/v1/admin/sources")
    def admin_sources(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        return {"items": srcs.view(s, app.state.lifecycle_sources)}

    @app.post("/api/v1/admin/sources/test")
    def test_source(body: SourceTestIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        """Connection test of a catalog source (fetch + parse, nothing stored). Only known keys."""
        try:
            res = srcs.test(body.key, eos_fetch=app.state.lifecycle_fetch, gh_fetch=app.state.versions_fetch,
                            kev_fetch=app.state.security_fetch["kev"])
        except KeyError:
            raise HTTPException(404, "unknown source")
        audit(s, p, "source.test", f"source:{body.key}", {"ok": res["ok"]})
        return res

    # ------------------------------------------------------------------ Report Studio / publications (Phase 6)
    def _report(s: Session, rid: uuid.UUID):
        rep = s.get(rs.Report, rid)
        if rep is None:
            raise HTTPException(404, "report not found")
        return rep

    def _studio(fn):
        try:
            return fn()
        except rs.StudioError as exc:
            raise HTTPException(409 if "conflict" in str(exc) or str(exc).startswith("이미 ") else 422, str(exc)) from exc

    @app.get("/api/v1/admin/reports")
    def list_reports(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return {"items": rs.list_reports(s)}

    @app.post("/api/v1/admin/reports", status_code=201)
    def create_report(body: ReportCreateIn, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        """데이터로 초안 생성 (approved data only; facts locked)."""
        rep = _studio(lambda: rs.create(s, body.kind, actor=p.subject, today=_today(), advisory_ids=body.advisory_ids,
                                       chrome=rs.chromium()))
        audit(s, p, "report.create", f"report:{rep.id}", {"kind": body.kind, "issue_key": rep.issue_key})
        return rs.report_view(s, rep)

    @app.get("/api/v1/admin/reports/{rid}")
    def get_report(rid: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return rs.report_view(s, _report(s, rid))

    @app.patch("/api/v1/admin/reports/{rid}/draft")
    def save_report(rid: uuid.UUID, body: ReportSaveIn, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        rep = _report(s, rid)
        rev = _studio(lambda: rs.save(s, rep, base_revision_no=body.base_revision_no, edits=body.edits, actor=p.subject,
                                      note=body.note))
        audit(s, p, "report.save", f"report:{rep.id}", {"revision_no": rev.revision_no})
        return rs.report_view(s, rep)

    @app.post("/api/v1/admin/reports/{rid}/restore")
    def restore_report(rid: uuid.UUID, body: RevisionIn, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        rep = _report(s, rid)
        rev = _studio(lambda: rs.restore(s, rep, body.revision_no, p.subject))
        audit(s, p, "report.restore", f"report:{rep.id}", {"from": body.revision_no, "revision_no": rev.revision_no})
        return rs.report_view(s, rep)

    @app.post("/api/v1/admin/reports/{rid}/approve")
    def approve_report(rid: uuid.UUID, body: RevisionIn, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        rep = _report(s, rid)
        _studio(lambda: rs.approve(s, rep, body.revision_no, p.subject, store=app.state.store, chrome=rs.chromium()))
        audit(s, p, "report.approve", f"report:{rep.id}", {"revision_no": body.revision_no})
        return rs.report_view(s, rep)

    @app.post("/api/v1/admin/reports/{rid}/publish")
    def publish_report(rid: uuid.UUID, body: RevisionIn, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        """발행: HTML/Markdown(+PDF when Chromium is configured; >1 A4 page blocks) from one approved revision."""
        rep = _report(s, rid)
        pub = _studio(lambda: rs.publish(s, rep, body.revision_no, actor=p.subject, store=app.state.store,
                                         chrome=rs.chromium()))
        audit(s, p, "report.publish", f"publication:{pub.id}", {"slug": pub.slug, "revision_no": body.revision_no,
                                                                 "pdf_pages": pub.pdf_pages})
        return rs.report_view(s, rep)

    @app.get("/api/v1/admin/reports/{rid}/preview.html", response_class=HTMLResponse)
    def preview_report(rid: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        rep = _report(s, rid)
        rev = rs.latest(s, rep)
        content = rs.issue_content(rev.snapshot_manifest, rep, img_src=ci.data_uri_resolver(s, app.state.store))
        return HTMLResponse(rs.pb.render_issue_html(content, br.current_revision(s)),
                            headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:"})

    # ------------------------------------------------------------------ 회사 이미지 (report block pictures, F09)
    def _image_response(s: Session, sha: str, cache: str) -> Response:
        img = ci.by_sha(s, sha)
        if img is None:
            raise HTTPException(404, "not found")
        return Response(app.state.store.get(img.object_key), media_type=img.mime,
                        headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'"})

    @app.get("/api/v1/admin/company-images")
    def list_company_images(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return {"items": ci.library(s), "max_bytes": ci.MAX_BYTES, "sizes": ci.SIZES}

    @app.post("/api/v1/admin/company-images", status_code=201)
    async def upload_company_image(file: UploadFile = File(...), title: str = Form(..., max_length=200),
                                   credit: str = Form(..., max_length=400), s: Session = Depends(db),
                                   p: Principal = Depends(require("editor"))):
        data = await file.read(ci.MAX_BYTES + 1)
        try:
            img = ci.upload(s, app.state.store, p.subject, data, title=title, credit=credit)
        except ci.ImageError as exc:
            bad(exc, 413 if len(data) > ci.MAX_BYTES else 422)
        audit(s, p, "company_image.upload", f"company_image:{img.sha256[:12]}", {"bytes": img.size_bytes})
        return ci.view(img)

    @app.get("/api/v1/admin/company-images/{sha}")
    def get_company_image(sha: str = Path_(pattern=r"^[0-9a-f]{64}$"), s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return _image_response(s, sha, "private, max-age=86400, immutable")

    @app.get("/api/v1/public/images/{sha}")
    def public_image(sha: str = Path_(pattern=r"^[0-9a-f]{64}$"), s: Session = Depends(db)):
        """Only pictures used by a live publication (drafts and withdrawn issues stay private)."""
        if not ci.publicly_used(s, sha):
            raise HTTPException(404, "not found")
        return _image_response(s, sha, "public, max-age=300")

    @app.get("/api/v1/admin/ai/status")
    def ai_status(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        from ..db.models import AiExecution
        recent = s.scalars(select(AiExecution).order_by(AiExecution.created_at.desc()).limit(10)).all()
        return {**ai.config(), "prompt_version": ai.PROMPT_VERSION,
                "recent": [{"task": r.task, "status": r.status, "provider": r.provider, "model": r.model,
                            "created_at": r.created_at.isoformat(), "created_by": r.created_by,
                            "tokens": [r.input_tokens, r.output_tokens]} for r in recent]}

    @app.post("/api/v1/admin/reports/{rid}/a4-check")
    def a4_check(rid: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        """A4 한 장 확인 for the latest saved revision (same renderer as publish). pages=None without Chromium."""
        rep = _report(s, rid)
        chrome = rs.chromium()
        pages = rs.a4_pages(s, rep, app.state.store, chrome) if chrome else None
        return {"pages": pages, "ok": pages == 1 if pages is not None else None, "revision_no": rs.latest(s, rep).revision_no}

    @app.post("/api/v1/admin/reports/{rid}/a4-fit")
    def a4_fit(rid: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        """A4에 맞추기: suggested 표시 개수 per table for the latest saved revision. A suggestion only -
        the editor applies it and saves a new revision."""
        rep = _report(s, rid)
        chrome = rs.chromium()
        if not chrome:
            raise HTTPException(422, "이 서버에는 PDF 렌더러가 없어 A4 맞춤을 계산할 수 없습니다")
        rev = rs.latest(s, rep)
        m, pages = rs.fit_a4(rev.snapshot_manifest, lambda mm: rs._pages(s, mm, app.state.store, chrome, rep))
        return {"pages": pages, "ok": pages == 1, "revision_no": rev.revision_no,
                "limits": {b["key"]: b.get("limit") for b in m["blocks"] if b["type"] == "table"}}

    @app.post("/api/v1/admin/reports/{rid}/ai-suggest")
    def ai_suggest(rid: uuid.UUID, body: AiSuggestIn, s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        """AI 초안 제안 for one block of the latest saved revision. A suggestion only - never applied here."""
        from ..db.models import AiExecution
        rep = _report(s, rid)
        rev = rs.latest(s, rep)
        block = next((b for b in rev.snapshot_manifest["blocks"] if b["key"] == body.block_key), None)
        if block is None or block["type"] == "foot":
            raise HTTPException(422, "이 블록은 AI 초안을 만들 수 없습니다")
        task = "topic" if block["type"] == "topic" else "block_text"
        res, ihash = ai.suggest(task, rev.snapshot_manifest, body.block_key)
        ex = AiExecution(provider=res.provider, model=res.model or "unknown", prompt_version=ai.PROMPT_VERSION, task=task,
                         report_id=rep.id, block_key=body.block_key, input_hash=ihash, output=res.output,
                         status=res.status, problems=res.problems, input_tokens=res.input_tokens,
                         output_tokens=res.output_tokens, request_id=res.request_id, created_by=p.subject)
        s.add(ex)
        s.flush()
        audit(s, p, "ai.suggest", f"report:{rep.id}", {"block": body.block_key, "status": res.status, "provider": res.provider})
        field = "topic" if task == "topic" else ("text" if block["type"] == "text" else "note")
        return {"execution_id": str(ex.id), "status": res.status, "output": res.output, "problems": res.problems,
                "provider": res.provider, "model": res.model, "apply_to": field, "revision_no": rev.revision_no}

    @app.get("/api/v1/admin/publications")
    def admin_publications(s: Session = Depends(db), p: Principal = Depends(require("editor"))):
        return {"items": [rs.pub_view(s, x) for x in s.scalars(select(Publication).order_by(Publication.published_at.desc()))]}

    @app.post("/api/v1/admin/publications/{pid}/withdraw")
    def withdraw_publication(pid: uuid.UUID, s: Session = Depends(db), p: Principal = Depends(require("publisher"))):
        pub = s.get(Publication, pid)
        if pub is None:
            raise HTTPException(404, "publication not found")
        if pub.withdrawn_at is None:
            pub.withdrawn_at = rs.utcnow()
        audit(s, p, "publication.withdraw", f"publication:{pub.id}", {"slug": pub.slug})
        return rs.pub_view(s, pub)

    @app.get("/api/v1/public/home")
    def public_home(s: Session = Depends(db)):
        """공개 홈: published data only (approved versions/advisories/EOS, published issues)."""
        return portal.home(s, _today())

    @app.get("/api/v1/public/reports")
    def public_reports(kind: Literal["weekly", "security"] | None = None, s: Session = Depends(db)):
        return {"items": rs.public_list(s, kind)}

    @app.get("/api/v1/public/reports/{slug}")
    def public_report(slug: str = Path_(max_length=128, pattern=r"^[a-z0-9-]+$"), s: Session = Depends(db)):
        d = rs.public_detail(s, slug)
        if d is None:
            raise HTTPException(404, "not found")
        return d

    @app.get("/api/v1/public/reports/{slug}/{fmt}")
    def public_report_file(fmt: Literal["html", "md", "pdf"], slug: str = Path_(max_length=128, pattern=r"^[a-z0-9-]+$"),
                           s: Session = Depends(db)):
        pub = s.scalar(select(Publication).where(Publication.slug == slug, Publication.withdrawn_at.is_(None)))
        key = getattr(pub, f"{fmt}_key", None) if pub else None
        if not key:
            raise HTTPException(404, "not found")
        media = {"html": "text/html; charset=utf-8", "md": "text/markdown; charset=utf-8", "pdf": "application/pdf"}[fmt]
        headers = {"Content-Disposition": f'{"inline" if fmt == "html" else "attachment"}; filename="{slug}.{fmt}"'}
        if fmt == "html":
            headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data: https:"
        return Response(app.state.store.get(key), media_type=media, headers=headers)

    # ------------------------------------------------------------------ Kubespray compatibility (Phase 3)
    @app.get("/api/v1/admin/compatibility")
    def admin_compat(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        return ksp.matrix(s, published_only=False, limit=8)

    @app.post("/api/v1/admin/compatibility/{action}")
    def compat_action(action: Literal["approve", "unpublish", "validate", "unvalidate"], body: CompatActionIn,
                      s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        """승인·공개 취소, and the manual 내부 검증 mark (with an optional note)."""
        res = ksp.set_state(s, body.ids, actor=p.subject, action=action, note=body.note)
        audit(s, p, f"compat.{action}", "compat", {"ids": [str(i) for i in body.ids], **res})
        return res

    @app.get("/api/v1/public/compatibility")
    def public_compat(s: Session = Depends(db)):
        return {**ksp.matrix(s, published_only=True),
                "notice": "Kubespray 태그별 기본값(해당 커밋의 설정 파일 기준)입니다. 모든 OS·CNI 조합의 지원을 뜻하지 않습니다."}

    # ------------------------------------------------------------------ security (Phase 4)
    PriorityQ = Query(default=[])

    @app.get("/api/v1/admin/security")
    def admin_security(priority: list[str] = PriorityQ, product: str | None = Query(default=None, max_length=64),
                       state: Literal["all", "pending", "changed"] = "all", q: str | None = Query(default=None, max_length=64),
                       s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        matching = sec.admin_list(s, priority_in=priority, product=product, state=state, q=q, limit=None)
        items = matching[:500]
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        return {"items": items, "matching": len(matching), "summary": sec.summary(s, _dt.now(_tz.utc) - _td(days=7)), "watch": sec.watch_state(s)}

    @app.post("/api/v1/admin/security/approve")
    def approve_security(body: VersionIdsIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        res = sec.set_approval(s, body.ids, actor=p.subject, approve=True)
        audit(s, p, "security.approve", "security:approve", {"ids": [str(i) for i in body.ids], **res})
        return res

    @app.post("/api/v1/admin/security/unpublish")
    def unpublish_security(body: VersionIdsIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        res = sec.set_approval(s, body.ids, actor=p.subject, approve=False)
        audit(s, p, "security.unpublish", "security:unpublish", {"ids": [str(i) for i in body.ids], **res})
        return res

    @app.put("/api/v1/admin/security/watch")
    def set_security_watch(body: WatchIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        """보안 감시 on/off. The 15-minute CronJob checks this and exits immediately when off."""
        st = sec.set_watch(s, body.enabled, p.subject)
        audit(s, p, "security.watch", "security:watch", {"enabled": body.enabled})
        return st

    @app.get("/api/v1/public/security")
    def public_security(priority: list[str] = PriorityQ, product: str | None = Query(default=None, max_length=64),
                        q: str | None = Query(default=None, max_length=64),
                        format: Literal["json", "csv"] = "json", s: Session = Depends(db)):
        """Approved snapshots only (a later vendor revision is shown after re-approval)."""
        items = sec.public_list(s, priority_in=priority, product=product, q=q)
        if format == "csv":
            import csv as _csv
            import io as _io
            cols = ["priority", "advisory_id", "cves", "product_slug", "title", "severity", "cvss_score", "kev",
                    "published_at", "source_url", "verified_at"]
            buf = _io.StringIO()
            w = _csv.writer(buf, lineterminator="\n")
            w.writerow(cols)
            for r in items:
                w.writerow([lh._csv_safe(" ".join(r[c]) if c == "cves" else r.get(c)) for c in cols])
            return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="security.csv"'})
        return {"items": items, "notice": "공식 보안 권고와 CISA KEV 기준입니다. 관리자 승인 후 공개되며, 고객 환경 영향은 별도 확인이 필요합니다."}

    # ------------------------------------------------------------------ versions (Phase 2)
    @app.get("/api/v1/admin/versions")
    def admin_versions(s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        items = vr.admin_view(s, _today())
        pending = sum(1 for it in items for r in it["rows"] if r["approval"] == "pending")
        return {"items": items, "pending_approval": pending}

    @app.post("/api/v1/admin/versions/approve")
    def approve_versions(body: VersionIdsIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        res = vr.set_approval(s, body.ids, actor=p.subject, approve=True)
        audit(s, p, "versions.approve", "versions:approve", {"ids": [str(i) for i in body.ids], **res})
        return res

    @app.post("/api/v1/admin/versions/unpublish")
    def unpublish_versions(body: VersionIdsIn, s: Session = Depends(db), p: Principal = Depends(require("admin"))):
        res = vr.set_approval(s, body.ids, actor=p.subject, approve=False)
        audit(s, p, "versions.unpublish", "versions:unpublish", {"ids": [str(i) for i in body.ids], **res})
        return res

    @app.get("/api/v1/public/versions")
    def public_versions(format: Literal["json", "csv"] = "json", s: Session = Depends(db)):
        """Approved rows only. Kubernetes minor lines carry the published EOS date when one exists."""
        items = vr.public_view(s, _today())
        if format == "csv":
            rows = [{"product": it["product"], **r} for it in items for r in it["rows"]]
            cols = ["product", "kind", "version", "minor", "channel", "released_at", "eos_end_date", "support",
                    "source_url", "verified_at"]
            import csv as _csv
            import io as _io
            buf = _io.StringIO()
            w = _csv.writer(buf, lineterminator="\n")
            w.writerow(cols)
            for r in rows:
                w.writerow([lh._csv_safe(r.get(c)) for c in cols])
            return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="versions.csv"'})
        return {"items": items, "notice": "각 버전은 공식 GitHub 릴리스 페이지 기준입니다. 관리자 승인 후 공개됩니다."}

    # ------------------------------------------------------------------ public
    @app.get("/api/v1/public/lifecycle")
    def public_lifecycle(status: StatusQ = "all",
                         end_from: date | None = None, end_to: date | None = None,
                         product: list[str] = Query(default=[]), phase: list[str] = Query(default=[]),
                         q: str | None = Query(default=None, max_length=64),
                         format: Literal["json", "csv"] = "json", s: Session = Depends(db)):
        """Only approved (published) revisions; auto publish is OFF."""
        return _lifecycle(s, published_only=True, status=status, end_from=end_from, end_to=end_to,
                          product=product, phase=phase, q=q, format=format)

    def _secret() -> bytes:
        raw = os.environ.get(settings.unsubscribe_secret_ref, "").encode()
        if len(raw) < 32:
            raise HTTPException(503, "unsubscribe not configured")
        return raw

    @app.get("/api/v1/public/unsubscribe", response_class=HTMLResponse)
    def unsubscribe_form(token: str = Query(max_length=512)):
        # GET never unsubscribes (mail scanners prefetch links); it renders a confirm form.
        from html import escape
        if rc.verify_unsubscribe_token(_secret(), token) is None:
            raise HTTPException(400, "invalid or expired link")
        return (f'<!doctype html><meta charset="utf-8"><title>수신 해지</title><form method="post">'
                f'<input type="hidden" name="token" value="{escape(token, quote=True)}">'
                f'<p>Playce Tech Intelligence 메일 수신을 해지하시겠습니까?</p><button>수신 해지</button></form>')

    @app.post("/api/v1/public/unsubscribe")
    async def unsubscribe(request: Request, s: Session = Depends(db)):
        token = request.query_params.get("token")
        if token is None:
            form = await request.form()
            token = str(form.get("token", ""))
        email = rc.verify_unsubscribe_token(_secret(), token[:512])
        if email is None:
            raise HTTPException(400, "invalid or expired link")
        rc.suppress(s, email, "unsubscribe")
        return {"unsubscribed": True}  # address not echoed

    # ------------------------------------------------------------------ file login
    def _set_cookies(resp: Response, session_value: str, csrf: str, max_age: int) -> None:
        resp.set_cookie(af.SESSION_COOKIE, session_value, max_age=max_age, httponly=True, samesite="strict",
                        secure=settings.cookie_secure, path="/")
        resp.set_cookie(af.CSRF_COOKIE, csrf, max_age=max_age, httponly=False, samesite="strict",
                        secure=settings.cookie_secure, path="/")

    @app.post("/api/v1/auth/login")
    def login(body: LoginIn, request: Request, response: Response, s: Session = Depends(db)):
        codec: af.SessionCodec | None = app.state.session_codec
        store: af.UserStore = app.state.user_store
        if codec is None or store.path is None:
            raise HTTPException(503, "login not configured")
        username = body.username.strip().lower()
        ip, reliable = client_ip.resolve(request)
        # IP key only when the client address is known (see ratelimit.py); username key always
        keys = [f"u:{username}"] + ([f"ip:{ip}"] if reliable else [])
        throttle: af.LoginThrottle = app.state.login_throttle
        _locked(throttle, keys)
        user = store.authenticate(username, body.password)
        if user is None:
            throttle.fail(keys)
            with Session(engine) as s2:  # own transaction: the request session rolls back on the 401
                s2.add(AuditLog(actor=username if af.USERNAME_RE.match(username) else "(invalid)",
                                action="auth.login_failed", target="session", meta={}))
                s2.commit()
            raise HTTPException(401, "invalid username or password")
        throttle.reset(f"u:{username}")
        value, csrf = codec.issue(user)
        _set_cookies(response, value, csrf, codec.ttl)
        s.add(AuditLog(actor=user.username, action="auth.login", target="session", meta={}))
        return {"subject": user.username, "role": user.role, "must_change": user.must_change}

    def _locked(throttle: af.LoginThrottle, keys: list[str]) -> None:
        """429 with the remaining lock time (Retry-After seconds) so the screen can show it."""
        wait = throttle.retry_after(keys)
        if wait:
            raise HTTPException(429, {"message": "too many failed attempts", "retry_after": wait,
                                      "max_failures": throttle.max, "window_seconds": throttle.window},
                                headers={"Retry-After": str(wait)})

    @app.post("/api/v1/auth/password")
    def change_password(body: PasswordChangeIn, request: Request, response: Response, s: Session = Depends(db)):
        p = session_principal(request)  # CSRF enforced; bearer principals have no file password
        if p is None:
            raise HTTPException(401, "authentication required")
        codec: af.SessionCodec = app.state.session_codec
        store: af.UserStore = app.state.user_store
        throttle: af.LoginThrottle = app.state.login_throttle
        keys = [f"u:{p.subject}"]
        _locked(throttle, keys)
        if store.authenticate(p.subject, body.current_password) is None:
            throttle.fail(keys)
            raise HTTPException(400, {"problems": ["현재 비밀번호가 올바르지 않습니다."]})
        problems = af.password_problems(p.subject, body.new_password, body.current_password)
        if problems:
            raise HTTPException(400, {"problems": problems})
        try:
            user = store.set_password(p.subject, body.new_password)
        except (af.UsersFileError, OSError):
            raise HTTPException(503, "users file could not be updated (check file/directory permissions)")
        throttle.reset(f"u:{p.subject}")
        value, csrf = codec.issue(user)  # old sessions (old fingerprint) are revoked
        _set_cookies(response, value, csrf, codec.ttl)
        s.add(AuditLog(actor=p.subject, action="auth.password_changed", target="session",
                       meta={"was_initial": p.must_change}))
        return {"changed": True}

    @app.post("/api/v1/auth/logout")
    def logout(request: Request, response: Response, s: Session = Depends(db)):
        p = session_principal(request)  # enforces CSRF when a valid session exists
        response.delete_cookie(af.SESSION_COOKIE, path="/", secure=settings.cookie_secure, httponly=True,
                               samesite="strict")
        response.delete_cookie(af.CSRF_COOKIE, path="/", secure=settings.cookie_secure, samesite="strict")
        if p:
            s.add(AuditLog(actor=p.subject, action="auth.logout", target="session", meta={}))
        return {"logged_out": True}

    @app.get("/api/v1/auth/me")
    def me(p: Principal = Depends(current_principal)):  # reachable while must_change is set
        return {"subject": p.subject, "role": p.role, "must_change": p.must_change}

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics(s: Session = Depends(db)):
        """Cluster-internal Prometheus metrics (the web server only proxies /api/*, so this is not public)."""
        return Response(ops.metrics(s), media_type="text/plain; version=0.0.4")

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    return app
