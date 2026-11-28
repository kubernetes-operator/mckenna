"""Campaigns + transactional outbox + worker step.

Flow: publication (already public) -> create_campaign (pending_approval) -> approve (publisher)
-> enqueue (outbox rows, one per recipient, in the same DB transaction) -> worker.process_due().
A mail failure never changes publication state.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db.models import (MailAttempt, MailCampaign, MailOutbox, MailSettings, Publication, RecipientGroup, utcnow)
from .message import RenderedMail, build_message, dedupe_key, stable_message_id
from .recipients import deliverable_members, is_suppressed
from .transports import ACCEPTED, PERMANENT, TEMPORARY, UNKNOWN, Transport

BACKOFF_SECONDS = [60, 300, 900, 3600, 3 * 3600]  # bounded exponential-ish


class CampaignError(ValueError):
    pass


def mail_settings(session: Session) -> MailSettings:
    row = session.get(MailSettings, 1)
    if row is None:
        row = MailSettings(id=1)  # defaults: enabled=False, transport=mock, auto_send=False
        session.add(row)
        session.flush()
    return row


def create_campaign(session: Session, *, publication: Publication, group: RecipientGroup, mode: str,
                    requested_by: str, idempotency_key: str) -> MailCampaign:
    """Idempotent: same key returns the existing campaign (duplicate request protection)."""
    existing = session.scalar(select(MailCampaign).where(MailCampaign.idempotency_key == idempotency_key))
    if existing is not None:
        if existing.publication_id != publication.id or existing.group_id != group.id or existing.mode != mode:
            raise CampaignError("idempotency key reused with different parameters")
        return existing
    if publication.withdrawn_at is not None:
        raise CampaignError("withdrawn publication cannot be mailed")
    if mode == "production" and group.kind == "test":
        raise CampaignError("test group cannot be used for production mode")
    if mode == "test" and group.kind != "test":
        raise CampaignError("test mode requires a test group")
    settings = mail_settings(session)
    expected = sum(1 for r in deliverable_members(session, group)
                   if r.consent_status == "subscribed" and not is_suppressed(session, r.email))
    c = MailCampaign(publication_id=publication.id, group_id=group.id, mode=mode, transport=settings.transport,
                     status="pending_approval", idempotency_key=idempotency_key, requested_by=requested_by,
                     expected_count=expected)
    session.add(c)
    session.flush()
    return c


def approve_and_enqueue(session: Session, campaign: MailCampaign, *, approver: str, confirmed_count: int,
                        sender_domain: str, allow_self_approval: bool = False) -> int:
    """Publisher confirms target and count; outbox rows are written in the same transaction."""
    if campaign.status != "pending_approval":
        raise CampaignError(f"campaign is {campaign.status}")
    if not allow_self_approval and approver == campaign.requested_by:
        raise CampaignError("requester cannot approve own campaign")
    if confirmed_count != campaign.expected_count:
        raise CampaignError("confirmed recipient count does not match")
    group = session.get(RecipientGroup, campaign.group_id)
    campaign.status, campaign.approved_by, campaign.approved_at = "queued", approver, utcnow()
    n = 0
    for r in deliverable_members(session, group):
        if r.consent_status != "subscribed":
            continue
        key = dedupe_key(str(campaign.publication_id), r.email, campaign.mode)
        if session.scalar(select(MailOutbox.id).where(MailOutbox.dedupe_key == key)) is not None:
            continue  # same publication already queued for this address in another campaign
        status = "suppressed" if is_suppressed(session, r.email) else "queued"
        session.add(MailOutbox(campaign_id=campaign.id, recipient_id=r.id, recipient_email=r.email,
                               message_id=stable_message_id(str(campaign.publication_id), r.email, campaign.mode,
                                                            sender_domain),
                               dedupe_key=key, status=status, next_attempt_at=utcnow()))
        n += status == "queued"
    session.flush()
    return n


def _claim(session: Session, now: datetime, limit: int) -> list[MailOutbox]:
    q = (select(MailOutbox).where(MailOutbox.status == "queued", MailOutbox.next_attempt_at <= now)
         .order_by(MailOutbox.created_at).limit(limit))
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    rows = list(session.scalars(q))
    for r in rows:
        r.status, r.updated_at = "sending", now
    session.flush()
    return rows


def rate_budget(session: Session, settings: MailSettings, now: datetime) -> int:
    """Remaining sends allowed in the sliding 60s window (shared across workers via mail_attempts)."""
    window_start = now - timedelta(seconds=60)
    recent = session.scalar(select(func.count()).select_from(MailAttempt)
                            .where(MailAttempt.started_at > window_start, MailAttempt.started_at <= now)) or 0
    return max(0, (settings.rate_per_minute or 0) - recent)


def _count_due(session: Session, now: datetime) -> int:
    return session.scalar(select(func.count()).select_from(MailOutbox)
                          .where(MailOutbox.status == "queued", MailOutbox.next_attempt_at <= now)) or 0


def process_due(session: Session, transport: Transport, render, *, now: datetime | None = None, limit: int = 50,
                unsubscribe_url_for=None) -> dict[str, int]:
    """One worker tick. `render(campaign) -> RenderedMail`. Returns outcome counts."""
    now = now or utcnow()
    settings = mail_settings(session)
    counts = {ACCEPTED: 0, TEMPORARY: 0, PERMANENT: 0, UNKNOWN: 0, "suppressed": 0, "deferred_by_rate": 0}
    budget = rate_budget(session, settings, now)
    due = _count_due(session, now)
    counts["deferred_by_rate"] = max(0, min(due, limit) - budget)
    rendered_cache: dict[uuid.UUID, RenderedMail] = {}
    for ob in _claim(session, now, min(limit, budget)) if budget > 0 else []:
        if is_suppressed(session, ob.recipient_email):  # unsubscribed after enqueue
            ob.status = "suppressed"
            counts["suppressed"] += 1
            continue
        camp = session.get(MailCampaign, ob.campaign_id)
        if camp.status == "canceled":
            ob.status, ob.last_error = "failed", "campaign canceled"
            continue
        camp.status = "sending"
        mail = rendered_cache.get(camp.id) or rendered_cache.setdefault(camp.id, render(camp))
        msg = build_message(sender_name=settings.sender_name, sender_address=settings.sender_address,
                            reply_to=settings.reply_to, to=ob.recipient_email, message_id=ob.message_id, mail=mail,
                            unsubscribe_url=unsubscribe_url_for(ob.recipient_email) if unsubscribe_url_for else None)
        ob.attempts += 1
        attempt = MailAttempt(outbox_id=ob.id, attempt_no=ob.attempts, started_at=now, outcome="unknown")
        session.add(attempt)
        res = transport.send(msg, settings.sender_address, ob.recipient_email)
        attempt.outcome, attempt.smtp_code, attempt.error, attempt.finished_at = res.outcome, res.smtp_code, res.error, utcnow()
        counts[res.outcome] += 1
        ob.last_error, ob.updated_at = res.error, utcnow()
        if res.outcome == ACCEPTED:
            ob.status, ob.accepted_at = "accepted", utcnow()
        elif res.outcome == TEMPORARY and ob.attempts < settings.max_attempts:
            delay = BACKOFF_SECONDS[min(ob.attempts - 1, len(BACKOFF_SECONDS) - 1)]
            ob.status, ob.next_attempt_at = "queued", now + timedelta(seconds=delay)
        elif res.outcome == UNKNOWN:
            ob.status = "unknown"  # never auto-resent; requires manual confirmation
        else:
            ob.status = "failed"
        session.flush()
    _refresh_campaigns(session)
    return counts


def _refresh_campaigns(session: Session) -> None:
    for camp in session.scalars(select(MailCampaign).where(MailCampaign.status.in_(("queued", "sending")))):
        statuses = [s for (s,) in session.execute(select(MailOutbox.status).where(MailOutbox.campaign_id == camp.id))]
        if any(s in ("queued", "sending") for s in statuses):
            continue
        camp.status = "completed" if all(s in ("accepted", "suppressed") for s in statuses) else "partial"
    session.flush()


def retry_failed(session: Session, outbox_id: uuid.UUID, *, actor: str, confirm_unknown: bool = False) -> MailOutbox:
    """Manual retry. `unknown` requires explicit confirmation that the earlier attempt was not delivered."""
    ob = session.get(MailOutbox, outbox_id)
    if ob is None:
        raise CampaignError("not found")
    if ob.status == "unknown" and not confirm_unknown:
        raise CampaignError("result unknown: confirm non-delivery before resending")
    if ob.status not in ("failed", "unknown"):
        raise CampaignError(f"cannot retry status {ob.status}")
    if is_suppressed(session, ob.recipient_email):
        raise CampaignError("recipient is suppressed")
    ob.status, ob.next_attempt_at, ob.updated_at = "queued", utcnow(), utcnow()
    ob.last_error = f"manual retry by {actor}"
    camp = session.get(MailCampaign, ob.campaign_id)
    if camp.status in ("completed", "partial"):
        camp.status = "queued"
    session.flush()
    return ob


def mark_bounced(session: Session, message_id: str) -> None:
    """Hook for DSN/bounce ingestion when available."""
    ob = session.scalar(select(MailOutbox).where(MailOutbox.message_id == message_id))
    if ob is not None:
        ob.status, ob.updated_at = "bounced", utcnow()
        session.flush()


def campaign_history(session: Session) -> list[dict]:
    """Admin-only history rows (requester, revision, group, counts by status, times)."""
    out = []
    for c in session.scalars(select(MailCampaign).order_by(MailCampaign.created_at.desc())):
        statuses: dict[str, int] = {}
        for (s,) in session.execute(select(MailOutbox.status).where(MailOutbox.campaign_id == c.id)):
            statuses[s] = statuses.get(s, 0) + 1
        pub = session.get(Publication, c.publication_id)
        out.append({"id": str(c.id), "publication_id": str(c.publication_id),
                    "revision_id": str(pub.revision_id) if pub else None, "group_id": str(c.group_id),
                    "mode": c.mode, "transport": c.transport, "status": c.status, "requested_by": c.requested_by,
                    "approved_by": c.approved_by, "expected_count": c.expected_count, "by_status": statuses,
                    "created_at": c.created_at.isoformat(), "approved_at": c.approved_at.isoformat() if c.approved_at else None})
    return out


def queue_metrics(session: Session, now: datetime | None = None) -> dict:
    """Operational view of the outbox (docs/08: 발송률 제한 및 큐 모니터링). No addresses."""
    now = now or utcnow()
    by_status = dict(session.execute(select(MailOutbox.status, func.count()).group_by(MailOutbox.status)).all())
    oldest = session.scalar(select(func.min(MailOutbox.created_at)).where(MailOutbox.status == "queued"))
    if oldest is not None and oldest.tzinfo is None:  # SQLite returns naive UTC
        from datetime import timezone
        oldest = oldest.replace(tzinfo=timezone.utc)
    hour_ago = now - timedelta(hours=1)
    attempts = dict(session.execute(select(MailAttempt.outcome, func.count())
                                    .where(MailAttempt.started_at > hour_ago).group_by(MailAttempt.outcome)).all())
    settings = mail_settings(session)
    return {"by_status": by_status, "due_now": _count_due(session, now),
            "oldest_queued_seconds": int((now - oldest).total_seconds()) if oldest else None,
            "attempts_last_hour": attempts, "rate_per_minute": settings.rate_per_minute,
            "rate_budget_now": rate_budget(session, settings, now),
            "needs_attention": by_status.get("failed", 0) + by_status.get("unknown", 0)}
