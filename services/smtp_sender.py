"""
SMTP sender via Active24 (SSL, port 465).
Handles sending emails from Jakub or Janka identity.
"""
import os
import ssl
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formataddr, make_msgid
from datetime import datetime
from models.database import db, Contact, Email, EmailQueue, AgentLog, Setting, now_utc

logger = logging.getLogger(__name__)

AGENT_DISPLAY_NAMES = {
    'jakub': 'Jakub zo Sportqo',
    'janka': 'Janka zo Sportqo',
}


def get_smtp_connection():
    host = os.environ['SMTP_HOST']
    port = int(os.environ.get('SMTP_PORT', 465))
    user = os.environ['SMTP_USER']
    password = os.environ['SMTP_PASSWORD']

    context = ssl.create_default_context()
    server = smtplib.SMTP_SSL(host, port, context=context)
    server.login(user, password)
    return server


def send_email(
    to_email: str,
    subject: str,
    body: str,
    agent: str,
    in_reply_to: str = None,
    references: str = None,
) -> str | None:
    """
    Send a single email. Returns Message-ID on success, None on failure.
    """
    smtp_user = os.environ['SMTP_USER']
    display_name = AGENT_DISPLAY_NAMES.get(agent, 'Jakub zo Sportqo')
    msg_id = make_msgid(domain='sportqo.sk')

    msg = MIMEMultipart('alternative')
    msg['From'] = formataddr((display_name, smtp_user))
    msg['To'] = to_email
    msg['Subject'] = subject
    msg['Message-ID'] = msg_id

    if in_reply_to:
        msg['In-Reply-To'] = in_reply_to
        msg['References'] = references or in_reply_to

    msg.attach(MIMEText(body, 'plain', 'utf-8'))

    try:
        server = get_smtp_connection()
        server.sendmail(smtp_user, to_email, msg.as_string())
        server.quit()
        logger.info(f'Email sent to {to_email} (agent={agent}, msg_id={msg_id})')
        return msg_id
    except Exception as e:
        logger.error(f'SMTP send failed to {to_email}: {e}')
        _log_error(agent, None, f'SMTP send failed: {e}', to_email)
        return None


def send_queue_item(queue_item: EmailQueue) -> bool:
    """
    Send an approved queue item. Updates DB records on success.
    Returns True on success.
    """
    contact = Contact.query.get(queue_item.contact_id)
    if not contact:
        return False

    if contact.status == 'unsubscribed':
        queue_item.status = 'cancelled'
        db.session.commit()
        return False

    # Find the last outbound message-id for threading
    last_sent = Email.query.filter_by(
        contact_id=contact.id,
        direction='outbound',
        is_sent=True,
    ).order_by(Email.sent_at.desc()).first()

    in_reply_to = None
    thread_id = None
    if last_sent:
        in_reply_to = last_sent.message_id
        thread_id = last_sent.thread_id or last_sent.message_id

    msg_id = send_email(
        to_email=contact.email,
        subject=queue_item.subject,
        body=queue_item.generated_body,
        agent=queue_item.agent,
        in_reply_to=in_reply_to,
        references=thread_id,
    )

    if msg_id:
        now = now_utc()

        # Record in emails table
        email_record = Email(
            contact_id=contact.id,
            direction='outbound',
            subject=queue_item.subject,
            body=queue_item.generated_body,
            sent_at=now,
            is_sent=True,
            message_id=msg_id,
            thread_id=thread_id or msg_id,
            agent=queue_item.agent,
            sequence_number=queue_item.sequence_number,
        )
        db.session.add(email_record)

        # Update queue item
        queue_item.status = 'sent'
        queue_item.sent_at = now

        # Update contact status
        if contact.status == 'new':
            contact.status = 'contacted'

            # Set warmup_start_date on first ever sent email
            if not Setting.get('warmup_start_date'):
                Setting.set('warmup_start_date', now.strftime('%Y-%m-%d'))

        db.session.commit()

        _log_sent(queue_item.agent, contact.id, queue_item.subject, str(email_record.id))
        return True

    return False


def send_approved_queue(limit: int = None) -> int:
    """
    Send all approved queue items (respects working hours 8:00-18:00 Slovak time).
    Returns count of sent emails.
    """
    import pytz
    tz = pytz.timezone('Europe/Bratislava')
    now_local = datetime.now(tz)

    if not (8 <= now_local.hour < 18):
        logger.info('Outside working hours (8:00-18:00), skipping send')
        return 0

    query = EmailQueue.query.filter_by(status='approved')
    if limit:
        query = query.limit(limit)
    items = query.all()

    count = 0
    for item in items:
        if send_queue_item(item):
            count += 1

    logger.info(f'Sent {count} approved emails')
    return count


def _log_sent(agent, contact_id, subject, email_id):
    try:
        log = AgentLog(
            action='email_sent',
            agent=agent,
            contact_id=contact_id,
            details={'subject': subject, 'email_id': email_id},
        )
        db.session.add(log)
        db.session.commit()
    except Exception as e:
        logger.error(f'Failed to log sent email: {e}')


def _log_error(agent, contact_id, message, extra=None):
    try:
        log = AgentLog(
            action='error',
            agent=agent or 'system',
            contact_id=contact_id,
            details={'error': message, 'extra': extra},
        )
        db.session.add(log)
        db.session.commit()
    except Exception as e:
        logger.error(f'Failed to log error: {e}')
