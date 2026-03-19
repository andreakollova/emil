"""
Emil — Sportqo multi-agent email outreach system.
Flask web app with dashboard, queue management, scraper, and settings.
"""
import os
import logging
from functools import wraps
from datetime import datetime, date
from flask import (
    Flask, render_template, request, redirect, url_for,
    jsonify, flash, Response
)
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-change-me')

# Database
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', '').replace(
    'postgres://', 'postgresql://', 1
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_pre_ping': True,
    'pool_recycle': 300,
}

from models.database import db, Contact, Email, EmailQueue, ScrapedSite, Setting, AgentLog, init_default_settings

db.init_app(app)

with app.app_context():
    db.create_all()
    init_default_settings()

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def check_auth(username, password):
    return username == 'admin' and password == os.environ.get('DASHBOARD_PASSWORD', 'changeme')


def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return Response(
                'Prístup zamietnutý. Zadaj prihlasovacie údaje.',
                401,
                {'WWW-Authenticate': 'Basic realm="Emil Dashboard"'},
            )
        return f(*args, **kwargs)
    return decorated


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route('/')
@requires_auth
def index():
    return redirect(url_for('dashboard'))


@app.route('/dashboard')
@requires_auth
def dashboard():
    sport = request.args.get('sport', '')
    city = request.args.get('city', '')
    country = request.args.get('country', '')
    status = request.args.get('status', '')
    agent = request.args.get('agent', '')
    search = request.args.get('search', '')

    query = Contact.query

    if sport:
        query = query.filter(Contact.sport == sport)
    if city:
        query = query.filter(Contact.city == city)
    if country:
        query = query.filter(Contact.country == country)
    if status:
        query = query.filter(Contact.status == status)
    if search:
        query = query.filter(
            (Contact.club_name.ilike(f'%{search}%')) |
            (Contact.email.ilike(f'%{search}%')) |
            (Contact.contact_name.ilike(f'%{search}%'))
        )

    if agent:
        # Filter by agent — join with emails table
        contact_ids = db.session.query(Email.contact_id).filter(
            Email.agent == agent, Email.direction == 'outbound'
        ).subquery()
        query = query.filter(Contact.id.in_(contact_ids))

    contacts = query.order_by(Contact.created_at.desc()).all()

    # Enrich with last sent / reply info
    enriched = []
    for c in contacts:
        last_sent = Email.query.filter_by(
            contact_id=c.id, direction='outbound', is_sent=True
        ).order_by(Email.sent_at.desc()).first()

        last_reply = Email.query.filter_by(
            contact_id=c.id, direction='inbound'
        ).order_by(Email.received_at.desc()).first()

        last_agent = last_sent.agent if last_sent else None

        enriched.append({
            'contact': c,
            'last_sent': last_sent,
            'last_reply': last_reply,
            'agent': last_agent,
        })

    # Filter options
    sports = [r[0] for r in db.session.query(Contact.sport).distinct().filter(Contact.sport != None).all()]
    cities = [r[0] for r in db.session.query(Contact.city).distinct().filter(Contact.city != None).all()]
    countries = [r[0] for r in db.session.query(Contact.country).distinct().filter(Contact.country != None).all()]

    # Stats
    stats = {
        'total': Contact.query.count(),
        'new': Contact.query.filter_by(status='new').count(),
        'contacted': Contact.query.filter_by(status='contacted').count(),
        'replied': Contact.query.filter_by(status='replied').count(),
        'escalated': Contact.query.filter_by(status='escalated').count(),
        'pending_queue': EmailQueue.query.filter_by(status='pending').count(),
    }

    return render_template(
        'dashboard.html',
        contacts=enriched,
        sports=sorted(sports),
        cities=sorted(cities),
        countries=sorted(countries),
        stats=stats,
        filters={'sport': sport, 'city': city, 'country': country,
                 'status': status, 'agent': agent, 'search': search},
    )


@app.route('/contact/<contact_id>/conversation')
@requires_auth
def conversation(contact_id):
    contact = Contact.query.get_or_404(contact_id)
    emails = Email.query.filter_by(contact_id=contact_id).order_by(Email.sent_at, Email.received_at).all()
    return render_template('conversation.html', contact=contact, emails=emails)


@app.route('/contact/<contact_id>/send', methods=['POST'])
@requires_auth
def manual_send(contact_id):
    contact = Contact.query.get_or_404(contact_id)
    from agents.email_agent import generate_email_for_contact
    item = generate_email_for_contact(contact)
    if item:
        item.status = 'approved'
        db.session.commit()
        from services.smtp_sender import send_queue_item
        send_queue_item(item)
        flash(f'Email odoslaný na {contact.email}', 'success')
    else:
        flash('Email sa nepodarilo vygenerovať (kontakt má unsubscribed status alebo dosiahol limit)', 'error')
    return redirect(url_for('dashboard'))


@app.route('/contact/<contact_id>/resolve', methods=['POST'])
@requires_auth
def resolve_contact(contact_id):
    contact = Contact.query.get_or_404(contact_id)
    contact.status = 'replied'
    db.session.commit()
    flash(f'Kontakt {contact.club_name} označený ako vybavený', 'success')
    return redirect(url_for('dashboard'))


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------

@app.route('/queue')
@requires_auth
def queue():
    items = EmailQueue.query.filter_by(status='pending').order_by(EmailQueue.created_at.desc()).all()
    enriched = []
    for item in items:
        contact = Contact.query.get(item.contact_id)
        enriched.append({'item': item, 'contact': contact})
    return render_template('queue.html', items=enriched)


@app.route('/queue/<item_id>/approve', methods=['POST'])
@requires_auth
def approve_queue_item(item_id):
    item = EmailQueue.query.get_or_404(item_id)
    item.status = 'approved'
    item.approved_at = datetime.utcnow()
    db.session.commit()
    from services.smtp_sender import send_queue_item
    send_queue_item(item)
    flash('Email schválený a odoslaný', 'success')
    return redirect(url_for('queue'))


@app.route('/queue/<item_id>/cancel', methods=['POST'])
@requires_auth
def cancel_queue_item(item_id):
    item = EmailQueue.query.get_or_404(item_id)
    item.status = 'cancelled'
    db.session.commit()
    flash('Email zrušený', 'info')
    return redirect(url_for('queue'))


@app.route('/queue/<item_id>/edit', methods=['GET', 'POST'])
@requires_auth
def edit_queue_item(item_id):
    item = EmailQueue.query.get_or_404(item_id)
    contact = Contact.query.get(item.contact_id)
    if request.method == 'POST':
        item.generated_body = request.form.get('body', item.generated_body)
        item.subject = request.form.get('subject', item.subject)
        item.status = 'approved'
        item.approved_at = datetime.utcnow()
        db.session.commit()
        from services.smtp_sender import send_queue_item
        send_queue_item(item)
        flash('Email upravený a odoslaný', 'success')
        return redirect(url_for('queue'))
    return render_template('edit_email.html', item=item, contact=contact)


@app.route('/queue/approve-all', methods=['POST'])
@requires_auth
def approve_all_queue():
    items = EmailQueue.query.filter_by(status='pending').all()
    now = datetime.utcnow()
    for item in items:
        item.status = 'approved'
        item.approved_at = now
    db.session.commit()
    from services.smtp_sender import send_approved_queue
    sent = send_approved_queue()
    flash(f'Schválených a odoslaných {sent} emailov', 'success')
    return redirect(url_for('queue'))


# ---------------------------------------------------------------------------
# Scraper
# ---------------------------------------------------------------------------

@app.route('/scraper')
@requires_auth
def scraper():
    sites = ScrapedSite.query.order_by(ScrapedSite.scraped_at.desc()).all()
    return render_template('scraper.html', sites=sites)


@app.route('/scraper/run', methods=['POST'])
@requires_auth
def run_scraper():
    import threading
    def _run():
        with app.app_context():
            try:
                from agents.scraper import scrape_slovensko
                stats = scrape_slovensko()
                logger.info(f'Manual scraper run completed: {stats}')
            except Exception as e:
                logger.error(f'Manual scraper run failed: {e}')
    threading.Thread(target=_run, daemon=True).start()
    flash('Scraper spustený na pozadí. Výsledky sa zobrazia za chvíľu.', 'info')
    return redirect(url_for('scraper'))


@app.route('/scraper/<site_id>/add-contact', methods=['POST'])
@requires_auth
def add_scraper_contact(site_id):
    from agents.scraper import add_scraped_site_to_contacts
    contact = add_scraped_site_to_contacts(site_id)
    if contact:
        flash(f'Kontakt {contact.email} pridaný', 'success')
    else:
        flash('Kontakt sa nepodarilo pridať (email nenájdený alebo duplikát)', 'error')
    return redirect(url_for('scraper'))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@app.route('/settings', methods=['GET', 'POST'])
@requires_auth
def settings():
    if request.method == 'POST':
        for key in ['auto_send', 'auto_reply', 'reply_delay_hours',
                    'daily_send_time', 'daily_limit', 'warmup_start_date']:
            val = request.form.get(key)
            if val is not None:
                Setting.set(key, val)
        flash('Nastavenia uložené', 'success')
        return redirect(url_for('settings'))

    s = {
        'auto_send': Setting.get('auto_send', 'false'),
        'auto_reply': Setting.get('auto_reply', 'false'),
        'reply_delay_hours': Setting.get('reply_delay_hours', '3'),
        'daily_send_time': Setting.get('daily_send_time', '09:00'),
        'daily_limit': Setting.get('daily_limit', '20'),
        'warmup_start_date': Setting.get('warmup_start_date', ''),
    }
    return render_template('settings.html', settings=s)


@app.route('/settings/run-outreach', methods=['POST'])
@requires_auth
def run_outreach():
    from agents.email_agent import generate_batch
    count = generate_batch()
    items = EmailQueue.query.filter_by(status='pending').all()
    for item in items:
        item.status = 'approved'
    db.session.commit()
    from services.smtp_sender import send_approved_queue
    sent = send_approved_queue()
    flash(f'Outreach spustený — vygenerovaných {count}, odoslaných {sent} emailov', 'success')
    return redirect(url_for('settings'))


# ---------------------------------------------------------------------------
# Slack slash commands (webhook endpoint)
# ---------------------------------------------------------------------------

@app.route('/slack/events', methods=['POST'])
def slack_events():
    from services.slack_bot import get_handler
    handler = get_handler()
    if handler:
        return handler.handle(request)
    return jsonify({'error': 'Slack not configured'}), 503


# ---------------------------------------------------------------------------
# API endpoints (JSON) for internal use
# ---------------------------------------------------------------------------

@app.route('/api/stats')
@requires_auth
def api_stats():
    today = date.today()
    sent_today = Email.query.filter(
        Email.direction == 'outbound',
        Email.is_sent == True,
        db.func.date(Email.sent_at) == today,
    ).count()
    return jsonify({
        'total_contacts': Contact.query.count(),
        'sent_today': sent_today,
        'pending_queue': EmailQueue.query.filter_by(status='pending').count(),
        'new': Contact.query.filter_by(status='new').count(),
        'contacted': Contact.query.filter_by(status='contacted').count(),
        'replied': Contact.query.filter_by(status='replied').count(),
        'escalated': Contact.query.filter_by(status='escalated').count(),
    })


if __name__ == '__main__':
    app.run(debug=True, port=5000)
