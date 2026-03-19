import uuid
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects.postgresql import UUID, JSON, ENUM
import pytz

db = SQLAlchemy()

SLOVAK_TZ = pytz.timezone('Europe/Bratislava')


def now_utc():
    return datetime.utcnow()


class Contact(db.Model):
    __tablename__ = 'contacts'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    club_name = db.Column(db.String(255), nullable=False)
    contact_name = db.Column(db.String(255), nullable=True)
    gender = db.Column(db.String(10), default='unknown')  # male/female/unknown
    sport = db.Column(db.String(100))
    city = db.Column(db.String(100))
    country = db.Column(db.String(100), default='Slovensko')
    email = db.Column(db.String(255), unique=True, nullable=False)
    source_url = db.Column(db.String(500))
    status = db.Column(db.String(20), default='new')  # new/contacted/replied/escalated/unsubscribed/no_response
    created_at = db.Column(db.DateTime, default=now_utc)

    emails = db.relationship('Email', backref='contact', lazy='dynamic')
    queue_items = db.relationship('EmailQueue', backref='contact', lazy='dynamic')

    def to_dict(self):
        return {
            'id': str(self.id),
            'club_name': self.club_name,
            'contact_name': self.contact_name,
            'gender': self.gender,
            'sport': self.sport,
            'city': self.city,
            'country': self.country,
            'email': self.email,
            'source_url': self.source_url,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class Email(db.Model):
    __tablename__ = 'emails'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contact_id = db.Column(UUID(as_uuid=True), db.ForeignKey('contacts.id'), nullable=False)
    direction = db.Column(db.String(10), nullable=False)  # outbound/inbound
    subject = db.Column(db.String(500))
    body = db.Column(db.Text)
    sent_at = db.Column(db.DateTime, nullable=True)
    received_at = db.Column(db.DateTime, nullable=True)
    scheduled_for = db.Column(db.DateTime, nullable=True)
    is_sent = db.Column(db.Boolean, default=False)
    is_read = db.Column(db.Boolean, default=False)
    thread_id = db.Column(db.String(255))
    message_id = db.Column(db.String(255))  # SMTP Message-ID header
    in_reply_to = db.Column(db.String(255))  # In-Reply-To header
    agent = db.Column(db.String(10))  # jakub/janka
    sequence_number = db.Column(db.Integer, default=1)  # 1=cold, 2=followup1, 3=followup2

    def to_dict(self):
        return {
            'id': str(self.id),
            'contact_id': str(self.contact_id),
            'direction': self.direction,
            'subject': self.subject,
            'body': self.body,
            'sent_at': self.sent_at.isoformat() if self.sent_at else None,
            'received_at': self.received_at.isoformat() if self.received_at else None,
            'scheduled_for': self.scheduled_for.isoformat() if self.scheduled_for else None,
            'is_sent': self.is_sent,
            'is_read': self.is_read,
            'thread_id': self.thread_id,
            'message_id': self.message_id,
            'agent': self.agent,
            'sequence_number': self.sequence_number,
        }


class EmailQueue(db.Model):
    __tablename__ = 'email_queue'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contact_id = db.Column(UUID(as_uuid=True), db.ForeignKey('contacts.id'), nullable=False)
    generated_body = db.Column(db.Text)
    subject = db.Column(db.String(500))
    agent = db.Column(db.String(10))  # jakub/janka
    sequence_number = db.Column(db.Integer, default=1)
    status = db.Column(db.String(20), default='pending')  # pending/approved/sent/cancelled
    created_at = db.Column(db.DateTime, default=now_utc)
    approved_at = db.Column(db.DateTime, nullable=True)
    sent_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            'id': str(self.id),
            'contact_id': str(self.contact_id),
            'generated_body': self.generated_body,
            'subject': self.subject,
            'agent': self.agent,
            'sequence_number': self.sequence_number,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'approved_at': self.approved_at.isoformat() if self.approved_at else None,
            'sent_at': self.sent_at.isoformat() if self.sent_at else None,
        }


class ScrapedSite(db.Model):
    __tablename__ = 'scraped_sites'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    url = db.Column(db.String(500))
    club_name = db.Column(db.String(255))
    sport = db.Column(db.String(100))
    city = db.Column(db.String(100))
    country = db.Column(db.String(100), default='Slovensko')
    email_found = db.Column(db.String(255), nullable=True)
    scraped_at = db.Column(db.DateTime, default=now_utc)
    added_to_contacts = db.Column(db.Boolean, default=False)

    def to_dict(self):
        return {
            'id': str(self.id),
            'url': self.url,
            'club_name': self.club_name,
            'sport': self.sport,
            'city': self.city,
            'country': self.country,
            'email_found': self.email_found,
            'scraped_at': self.scraped_at.isoformat() if self.scraped_at else None,
            'added_to_contacts': self.added_to_contacts,
        }


class Setting(db.Model):
    __tablename__ = 'settings'

    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.String(500))

    @classmethod
    def get(cls, key, default=None):
        row = cls.query.filter_by(key=key).first()
        return row.value if row else default

    @classmethod
    def set(cls, key, value):
        row = cls.query.filter_by(key=key).first()
        if row:
            row.value = str(value)
        else:
            db.session.add(cls(key=key, value=str(value)))
        db.session.commit()


class AgentLog(db.Model):
    __tablename__ = 'agent_logs'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    action = db.Column(db.String(50), nullable=False)  # email_sent, email_received, escalation, scraper_run, error, scheduler_job
    agent = db.Column(db.String(20))  # jakub/janka/scraper/system
    contact_id = db.Column(UUID(as_uuid=True), nullable=True)
    details = db.Column(JSON)
    created_at = db.Column(db.DateTime, default=now_utc)

    def to_dict(self):
        return {
            'id': str(self.id),
            'action': self.action,
            'agent': self.agent,
            'contact_id': str(self.contact_id) if self.contact_id else None,
            'details': self.details,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


def init_default_settings():
    """Insert default settings if they don't exist."""
    defaults = {
        'auto_send': 'false',
        'auto_reply': 'false',
        'reply_delay_hours': '3',
        'daily_send_time': '09:00',
        'daily_limit': '20',
        'warmup_start_date': '',
    }
    for key, value in defaults.items():
        if not Setting.query.filter_by(key=key).first():
            db.session.add(Setting(key=key, value=value))
    db.session.commit()
