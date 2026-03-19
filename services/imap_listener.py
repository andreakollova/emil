"""
IMAP background worker — checks inbox every 60 seconds,
processes incoming emails, classifies them, and queues replies.
"""
import os
import imaplib
import email
import logging
import time
from email.header import decode_header
from datetime import datetime, timedelta
import pytz

logger = logging.getLogger(__name__)
SLOVAK_TZ = pytz.timezone('Europe/Bratislava')


def decode_str(s):
    if not s:
        return ''
    parts = decode_header(s)
    result = []
    for part, charset in parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or 'utf-8', errors='replace'))
        else:
            result.append(part)
    return ''.join(result)


def get_imap_connection():
    host = os.environ['IMAP_HOST']
    port = int(os.environ.get('IMAP_PORT', 993))
    user = os.environ['IMAP_USER']
    password = os.environ['IMAP_PASSWORD']

    mail = imaplib.IMAP4_SSL(host, port)
    mail.login(user, password)
    return mail


def get_email_body(msg) -> str:
    body = ''
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            if ct == 'text/plain' and 'attachment' not in str(part.get('Content-Disposition', '')):
                try:
                    body = part.get_payload(decode=True).decode(
                        part.get_content_charset() or 'utf-8', errors='replace'
                    )
                    break
                except Exception:
                    pass
    else:
        try:
            body = msg.get_payload(decode=True).decode(
                msg.get_content_charset() or 'utf-8', errors='replace'
            )
        except Exception:
            pass
    return body


def is_working_hours() -> bool:
    now = datetime.now(SLOVAK_TZ)
    return 8 <= now.hour < 18 and now.weekday() < 5  # Mon-Fri


def next_working_time() -> datetime:
    """Return next 08:01 working day in Slovak time."""
    now = datetime.now(SLOVAK_TZ)
    candidate = now.replace(hour=8, minute=1, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def process_incoming_email(raw_msg, uid: str, app):
    """Process a single incoming email within Flask app context."""
    from models.database import db, Contact, Email, EmailQueue, AgentLog, Setting
    from agents.classifier import classify_email, generate_simple_reply
    from services.slack_bot import notify_escalation

    msg = email.message_from_bytes(raw_msg)
    from_addr = email.utils.parseaddr(msg.get('From', ''))[1].lower()
    subject = decode_str(msg.get('Subject', ''))
    body = get_email_body(msg)
    message_id = msg.get('Message-ID', '').strip()
    in_reply_to = msg.get('In-Reply-To', '').strip()
    date_str = msg.get('Date', '')

    try:
        received_at = email.utils.parsedate_to_datetime(date_str).replace(tzinfo=None)
    except Exception:
        received_at = datetime.utcnow()

    # Find matching contact
    contact = Contact.query.filter_by(email=from_addr).first()
    if not contact:
        logger.info(f'Received email from unknown address {from_addr}, skipping')
        return

    if contact.status == 'unsubscribed':
        logger.info(f'Ignoring email from unsubscribed contact {from_addr}')
        return

    # Check duplicate (same message_id)
    if message_id:
        existing = Email.query.filter_by(message_id=message_id).first()
        if existing:
            return

    # Find thread_id by matching In-Reply-To with sent emails
    thread_id = None
    agent = 'jakub'
    if in_reply_to:
        sent_email = Email.query.filter_by(message_id=in_reply_to).first()
        if sent_email:
            thread_id = sent_email.thread_id or sent_email.message_id
            agent = sent_email.agent or 'jakub'
    if not thread_id:
        last_sent = Email.query.filter_by(
            contact_id=contact.id, direction='outbound', is_sent=True
        ).order_by(Email.sent_at.desc()).first()
        if last_sent:
            thread_id = last_sent.thread_id or last_sent.message_id
            agent = last_sent.agent or 'jakub'

    # Save inbound email
    inbound = Email(
        contact_id=contact.id,
        direction='inbound',
        subject=subject,
        body=body,
        received_at=received_at,
        is_sent=False,
        is_read=False,
        message_id=message_id,
        in_reply_to=in_reply_to,
        thread_id=thread_id,
        agent=agent,
    )
    db.session.add(inbound)
    db.session.commit()

    # Log
    _log(app, 'email_received', agent, contact.id, {
        'subject': subject, 'from': from_addr, 'message_id': message_id
    })

    # Classify
    result = classify_email(subject, body)
    classification = result['classification']

    _log(app, 'email_classified', agent, contact.id, {
        'classification': classification, 'subject': subject
    })

    if classification == 'UNSUBSCRIBE':
        contact.status = 'unsubscribed'
        db.session.commit()
        logger.info(f'Contact {from_addr} unsubscribed')
        return

    if classification == 'SPAM':
        logger.info(f'Marked as spam from {from_addr}')
        return

    if classification == 'ESCALATE':
        contact.status = 'escalated'
        db.session.commit()
        notify_escalation(contact, subject, body, result.get('suggested_reply', ''))
        _log(app, 'escalation', agent, contact.id, {
            'subject': subject, 'suggested_reply': result.get('suggested_reply', '')
        })
        return

    # SIMPLE_REPLY — schedule auto reply
    if classification == 'SIMPLE_REPLY':
        contact.status = 'replied'
        db.session.commit()

        delay_hours = int(Setting.get('reply_delay_hours', 3))
        auto_reply = Setting.get('auto_reply', 'false').lower() == 'true'

        if not auto_reply:
            logger.info(f'auto_reply disabled, not queueing reply for {from_addr}')
            return

        reply_body = generate_simple_reply(subject, body, agent)
        if not reply_body:
            return

        # Schedule: delay_hours from now, but only during working hours
        scheduled = datetime.utcnow() + timedelta(hours=delay_hours)
        local_scheduled = scheduled.astimezone(SLOVAK_TZ) if scheduled.tzinfo else SLOVAK_TZ.localize(scheduled)
        if not (8 <= local_scheduled.hour < 18):
            next_wt = next_working_time()
            scheduled = next_wt.astimezone(pytz.utc).replace(tzinfo=None)

        reply_subject = subject if subject.startswith('Re:') else f'Re: {subject}'
        queue_item = EmailQueue(
            contact_id=contact.id,
            generated_body=reply_body,
            subject=reply_subject,
            agent=agent,
            sequence_number=0,  # 0 = reply, not outreach sequence
            status='approved',  # Auto-approve simple replies
        )
        db.session.add(queue_item)
        db.session.commit()


def _log(app, action, agent, contact_id, details):
    try:
        from models.database import db, AgentLog
        with app.app_context():
            log = AgentLog(action=action, agent=agent, contact_id=contact_id, details=details)
            db.session.add(log)
            db.session.commit()
    except Exception as e:
        logger.error(f'Failed to write log: {e}')


def check_inbox(app):
    """Check inbox for new unseen emails. Called by scheduler or loop."""
    with app.app_context():
        try:
            mail = get_imap_connection()
            mail.select('INBOX')
            _, data = mail.search(None, 'UNSEEN')
            uids = data[0].split()

            if not uids:
                mail.logout()
                return

            logger.info(f'Found {len(uids)} unseen emails')

            for uid in uids:
                try:
                    _, msg_data = mail.fetch(uid, '(RFC822)')
                    raw_msg = msg_data[0][1]
                    process_incoming_email(raw_msg, uid.decode(), app)
                    # Mark as seen
                    mail.store(uid, '+FLAGS', '\\Seen')
                except Exception as e:
                    logger.error(f'Error processing email uid={uid}: {e}')

            mail.logout()

        except Exception as e:
            logger.error(f'IMAP check failed: {e}')
            from models.database import db, AgentLog
            try:
                log = AgentLog(action='error', agent='system', details={'error': f'IMAP check failed: {e}'})
                db.session.add(log)
                db.session.commit()
            except Exception:
                pass


def run_imap_worker(app):
    """Blocking loop — runs as background worker on Render."""
    logger.info('IMAP worker started')
    while True:
        try:
            check_inbox(app)
        except Exception as e:
            logger.error(f'IMAP worker loop error: {e}')
        time.sleep(60)
