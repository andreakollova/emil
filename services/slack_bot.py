"""
Slack integration — Incoming Webhooks for notifications + Slack Bolt for slash commands.
"""
import os
import logging
import requests
from slack_bolt import App
from slack_bolt.adapter.flask import SlackRequestHandler

logger = logging.getLogger(__name__)

# Initialized lazily
_bolt_app = None
_handler = None


def get_bolt_app():
    global _bolt_app, _handler
    if _bolt_app is None:
        token = os.environ.get('SLACK_BOT_TOKEN')
        signing_secret = os.environ.get('SLACK_SIGNING_SECRET')
        if token and signing_secret:
            _bolt_app = App(token=token, signing_secret=signing_secret)
            _register_commands(_bolt_app)
            _handler = SlackRequestHandler(_bolt_app)
    return _bolt_app


def get_handler():
    get_bolt_app()
    return _handler


def send_webhook(text: str, blocks: list = None):
    """Send a message via Incoming Webhook."""
    webhook_url = os.environ.get('SLACK_WEBHOOK_URL')
    if not webhook_url:
        logger.warning('SLACK_WEBHOOK_URL not set, skipping notification')
        return

    payload = {'text': text}
    if blocks:
        payload['blocks'] = blocks

    try:
        resp = requests.post(webhook_url, json=payload, timeout=5)
        resp.raise_for_status()
    except Exception as e:
        logger.error(f'Slack webhook failed: {e}')


def notify_escalation(contact, subject: str, body: str, suggested_reply: str = ''):
    """Send escalation notification to Slack."""
    name = contact.contact_name or contact.club_name
    preview = (body or '')[:200]

    text = (
        f"🔔 *Nový email od {name}* ({contact.club_name})\n"
        f"*Téma:* {subject}\n"
        f"*Obsah:* {preview}\n"
        f"*Navrhovaná odpoveď:* {suggested_reply[:300] if suggested_reply else '—'}\n"
        f"✅ Schváliť | ✏️ Upraviť v dashboarde: "
        f"{os.environ.get('APP_URL', 'https://your-app.onrender.com')}/dashboard"
    )
    send_webhook(text)


def send_daily_brief(stats: dict):
    """Send daily summary to Slack."""
    text = (
        f"📊 *Denný prehľad Emil*\n"
        f"Odoslaných dnes: *{stats.get('sent_today', 0)}* emailov\n"
        f"Nových odpovedí: *{stats.get('new_replies', 0)}*\n"
        f"Čakajúcich na schválenie: *{stats.get('pending_approval', 0)}*\n"
        f"Nových kontaktov (scraper): *{stats.get('new_contacts', 0)}*"
    )
    send_webhook(text)


def notify_outreach_done(count: int):
    send_webhook(f'✅ Outreach dokončený — odoslaných {count} emailov')


def _register_commands(app: App):
    """Register /emil slash commands."""

    @app.command('/emil')
    def handle_emil(ack, respond, command):
        ack()
        text = (command.get('text') or '').strip().lower()
        parts = text.split()
        sub = parts[0] if parts else 'status'

        if sub == 'status':
            respond(_get_status_text())
        elif sub == 'pause':
            _set_auto_send(False)
            respond('⏸ Automatické odosielanie *pozastavené*.')
        elif sub == 'resume':
            _set_auto_send(True)
            respond('▶️ Automatické odosielanie *obnovené*.')
        elif sub == 'send':
            count = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
            sent = _trigger_send(count)
            respond(f'📤 Spustený outreach — odoslaných *{sent}* emailov.')
        else:
            respond(
                'Dostupné príkazy:\n'
                '`/emil status` — aktuálny prehľad\n'
                '`/emil pause` — pozastaví auto-send\n'
                '`/emil resume` — obnoví auto-send\n'
                '`/emil send [počet]` — spustí outreach'
            )


def _get_status_text() -> str:
    try:
        from models.database import Contact, Email, EmailQueue, Setting
        from datetime import datetime, date
        total = Contact.query.count()
        pending = EmailQueue.query.filter_by(status='pending').count()
        auto_send = Setting.get('auto_send', 'false')
        today = date.today()
        sent_today = Email.query.filter(
            Email.direction == 'outbound',
            Email.is_sent == True,
            db.func.date(Email.sent_at) == today,
        ).count()
        return (
            f'📊 *Status Emil*\n'
            f'Celkom kontaktov: *{total}*\n'
            f'Odoslaných dnes: *{sent_today}*\n'
            f'Čaká na schválenie: *{pending}*\n'
            f'Auto-send: *{"zapnutý" if auto_send == "true" else "vypnutý"}*'
        )
    except Exception as e:
        return f'Chyba pri načítaní statusu: {e}'


def _set_auto_send(enabled: bool):
    try:
        from models.database import Setting
        Setting.set('auto_send', 'true' if enabled else 'false')
    except Exception as e:
        logger.error(f'Failed to set auto_send: {e}')


def _trigger_send(count: int) -> int:
    try:
        from services.smtp_sender import send_approved_queue
        from agents.email_agent import generate_batch
        generated = generate_batch(limit=count)
        # Auto-approve and send
        from models.database import EmailQueue
        items = EmailQueue.query.filter_by(status='pending').limit(count).all()
        for item in items:
            item.status = 'approved'
        from models.database import db
        db.session.commit()
        sent = send_approved_queue(limit=count)
        return sent
    except Exception as e:
        logger.error(f'Trigger send failed: {e}')
        return 0


# Import db here to avoid circular import issues in _get_status_text
try:
    from models.database import db
except ImportError:
    pass
