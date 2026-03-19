"""
APScheduler jobs — runs inside background worker on Render.
"""
import logging
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz

logger = logging.getLogger(__name__)
SLOVAK_TZ = pytz.timezone('Europe/Bratislava')


def create_scheduler(app):
    scheduler = BlockingScheduler(timezone=SLOVAK_TZ)

    # 1. Check and send approved emails — every 15 minutes during working hours
    @scheduler.scheduled_job(CronTrigger(hour='8-17', minute='*/15', timezone=SLOVAK_TZ))
    def job_send_emails():
        with app.app_context():
            try:
                from models.database import Setting
                auto_send = Setting.get('auto_send', 'false').lower() == 'true'
                if not auto_send:
                    return
                from services.smtp_sender import send_approved_queue
                sent = send_approved_queue()
                if sent:
                    logger.info(f'Scheduler sent {sent} emails')
                    from models.database import AgentLog, db
                    log = AgentLog(action='scheduler_job', agent='system',
                                   details={'job': 'send_emails', 'sent': sent})
                    db.session.add(log)
                    db.session.commit()
            except Exception as e:
                logger.error(f'send_emails job error: {e}')

    # 2. Generate follow-ups — every day at 08:05
    @scheduler.scheduled_job(CronTrigger(hour=8, minute=5, timezone=SLOVAK_TZ))
    def job_generate_followups():
        with app.app_context():
            try:
                from agents.email_agent import generate_followups
                count = generate_followups()
                logger.info(f'Generated {count} follow-up emails')
                from models.database import AgentLog, db
                log = AgentLog(action='scheduler_job', agent='system',
                               details={'job': 'generate_followups', 'count': count})
                db.session.add(log)
                db.session.commit()
            except Exception as e:
                logger.error(f'generate_followups job error: {e}')

    # 3. Generate cold outreach batch — daily at configured time (default 09:00)
    @scheduler.scheduled_job(CronTrigger(hour=9, minute=0, timezone=SLOVAK_TZ))
    def job_daily_outreach():
        with app.app_context():
            try:
                from models.database import Setting
                auto_send = Setting.get('auto_send', 'false').lower() == 'true'
                if not auto_send:
                    return
                from agents.email_agent import generate_batch
                count = generate_batch()
                logger.info(f'Daily outreach: generated {count} emails')
                # Auto-approve
                from models.database import EmailQueue, db
                items = EmailQueue.query.filter_by(status='pending').all()
                for item in items:
                    item.status = 'approved'
                db.session.commit()
            except Exception as e:
                logger.error(f'daily_outreach job error: {e}')

    # 4. Daily Slack brief — every day at 09:00
    @scheduler.scheduled_job(CronTrigger(hour=9, minute=0, timezone=SLOVAK_TZ))
    def job_daily_brief():
        with app.app_context():
            try:
                from datetime import date
                from models.database import Email, EmailQueue, Contact, db
                today = date.today()
                sent_today = Email.query.filter(
                    Email.direction == 'outbound',
                    Email.is_sent == True,
                    db.func.date(Email.sent_at) == today,
                ).count()
                new_replies = Email.query.filter(
                    Email.direction == 'inbound',
                    db.func.date(Email.received_at) == today,
                ).count()
                pending = EmailQueue.query.filter_by(status='pending').count()
                from agents.scraper import ScrapedSite
                new_scraped = Contact.query.filter(
                    db.func.date(Contact.created_at) == today,
                ).count()

                from services.slack_bot import send_daily_brief
                send_daily_brief({
                    'sent_today': sent_today,
                    'new_replies': new_replies,
                    'pending_approval': pending,
                    'new_contacts': new_scraped,
                })
            except Exception as e:
                logger.error(f'daily_brief job error: {e}')

    # 5. IMAP check — every 60 seconds
    @scheduler.scheduled_job('interval', seconds=60)
    def job_check_imap():
        with app.app_context():
            try:
                from services.imap_listener import check_inbox
                check_inbox(app)
            except Exception as e:
                logger.error(f'IMAP check job error: {e}')

    # 6. Scraper — every Monday at 08:19 Slovak time
    @scheduler.scheduled_job(CronTrigger(
        day_of_week='mon', hour=8, minute=19, timezone=SLOVAK_TZ
    ))
    def job_weekly_scraper():
        with app.app_context():
            try:
                from agents.scraper import scrape_slovensko
                stats = scrape_slovensko()
                logger.info(f'Weekly scraper done: {stats}')
            except Exception as e:
                logger.error(f'Weekly scraper job error: {e}')

    return scheduler


def run_worker(app):
    """Entry point for Render background worker."""
    logger.info('Starting Emil background worker...')
    scheduler = create_scheduler(app)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info('Worker stopped')
