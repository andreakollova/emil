"""
Email agent — generates outbound emails for Jakub (male/club) and Janka (female).
Uses exact templates, personalizes only the greeting.
"""
import logging
from models.database import db, Contact, Email, EmailQueue, Setting, AgentLog, now_utc

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Templates — exact content, never modify the body
# ---------------------------------------------------------------------------

JAKUB_COLD = """Dobrý deň {greeting},

stojím za projektom Sportqo - nedávno sme dokončili a spustili prvú celoslovenskú platformu, ktorá nám dáva veľký zmysel - ľudia si tu môžu jednoducho nájsť a rezervovať športové tréningy vo svojom okolí.

Napadli ste nám, pretože to, čo robíte, by mohlo zaujať viac ľudí vo vašom meste.

Pozrite si: sportqo.com

Ak by vám to dávalo zmysel, pokojne sa zaregistrujte - registrácia je zdarma, trvá pár minút a môže vám priniesť nových klientov: partner.sportqo.com

Ak máte akékoľvek otázky, pokojne napíšte, alebo si môžeme dať krátky call a ukážem vám to osobne 🙂 https://calendly.com/ahoj-sportqo

Ďakujem a držím palce v tom, čo robíte

Jakub Baláž
Tím Sportqo sportqo.com
treningy@sportqo.com"""

JANKA_COLD = """Dobrý deň {greeting},

stojím za projektom Sportqo - nedávno sme dokončili a spustili prvú celoslovenskú platformu, ktorá nám dáva veľký zmysel - ľudia si tu môžu jednoducho nájsť a rezervovať športové tréningy vo svojom okolí.

Pozrite si: sportqo.com

Ak by vám to dávalo zmysel, pokojne sa zaregistrujte - registrácia je zdarma, trvá pár minút a môže vám priniesť nových klientov: partner.sportqo.com

Ak by ste mali akékoľvek otázky, pokojne napíšte, alebo si môžeme dať krátky call a rada vám to ukážem 🙂 https://calendly.com/ahoj-sportqo

Ďakujem a držím palce v tom, čo robíte

Janka Hudáková
Tím Sportqo sportqo.com
treningy@sportqo.com"""

JAKUB_FOLLOWUP1 = """Dobrý deň {greeting},

pred týždňom som vám písal ohľadom Sportqo, tak sa len krátko ozývam, či ste mali priestor sa na to pozrieť.

Viem, že takých správ chodí veľa, takže to skrátim - registrácia je zdarma, trvá pár minút a môže vám priniesť nových klientov bez extra námahy. Link: sportqo.com Registracia: partner.sportqo.com

Ak by vás to zaujalo, rád vám to ukážem na krátkom calle 🙂 Termín booknete tu: https://calendly.com/ahoj-sportqo

Jakub Baláž
tím Sportqo
treningy@sportqo.com"""

JANKA_FOLLOWUP1 = """Dobrý deň {greeting},

pred týždňom som vám písala ohľadom Sportqo, tak sa len krátko ozývam, či ste mali chvíľu sa na to pozrieť.

Viem, že takých správ chodí veľa, preto to len v skratke – registrácia je zdarma, trvá pár minút a môže vám priniesť nových klientov bez extra námahy.

Viac info nájdete tu: sportqo.com

Registrácia: partner.sportqo.com

Ak by vás to zaujalo, rada vám to ukážem na krátkom calle 🙂 Termín si môžete vybrať tu: https://calendly.com/ahoj-sportqo

Janka Hudáková
Sportqo
treningy@sportqo.com"""

JAKUB_FOLLOWUP2 = """Dobrý deň {greeting},

sľubujem, že toto je môj posledný email 🙂

Ak Sportqo pre vás teraz nie je aktuálne, úplne tomu rozumiem.

Len mi príde škoda sa vám ešte raz nepripomenúť — pretože to, čo robíte, by si mohlo nájsť viac ľudí vo vašom meste.

Viac info nájdete tu: sportqo.com

Registrácia: partner.sportqo.com

Ak by ste sa k tomu niekedy chceli vrátiť alebo to len nezáväzne skúsiť, dvere máte u nás otvorené.

Držím palce v tom, čo robíte
Jakub Baláž
tím Sportqo
treningy@sportqo.com"""

JANKA_FOLLOWUP2 = """Dobrý deň {greeting},

sľubujem, že toto je môj posledný email 🙂

Ak Sportqo pre vás teraz nie je aktuálne, úplne tomu rozumiem.

Len mi príde škoda sa vám ešte raz nepripomenúť - pretože to, čo robíte, by si mohlo nájsť viac ľudí vo vašom meste.

Viac info nájdete tu: sportqo.com

Registrácia: partner.sportqo.com

Ak by ste sa k tomu niekedy chceli vrátiť alebo to len nezáväzne skúsiť, budem rada 🙂

Držím palce v tom, čo robíte
Janka Hudáková
Sportqo
treningy@sportqo.com"""

SUBJECTS = {
    1: "Sportqo — nová platforma pre rezervácie tréningov",
    2: "Re: Sportqo — krátka pripomienka",
    3: "Re: Sportqo — posledný email odo mňa 🙂",
}

TEMPLATES = {
    ('jakub', 1): JAKUB_COLD,
    ('jakub', 2): JAKUB_FOLLOWUP1,
    ('jakub', 3): JAKUB_FOLLOWUP2,
    ('janka', 1): JANKA_COLD,
    ('janka', 2): JANKA_FOLLOWUP1,
    ('janka', 3): JANKA_FOLLOWUP2,
}


def detect_gender(contact_name: str) -> str:
    """Use GPT to detect gender from a Slovak/Czech name."""
    if not contact_name or not contact_name.strip():
        return 'unknown'
    try:
        from openai import OpenAI
        import os
        client = OpenAI(api_key=os.environ['OPENAI_API_KEY'])
        resp = client.chat.completions.create(
            model='gpt-4o-mini',
            messages=[
                {
                    'role': 'system',
                    'content': (
                        'You detect gender from Slovak or Czech first names. '
                        'Reply with exactly one word: male, female, or unknown. '
                        'Use "unknown" only if truly ambiguous or not a name.'
                    ),
                },
                {'role': 'user', 'content': f'Name: {contact_name}'},
            ],
            max_tokens=5,
            temperature=0,
        )
        result = resp.choices[0].message.content.strip().lower()
        if result in ('male', 'female', 'unknown'):
            return result
        return 'unknown'
    except Exception as e:
        logger.error(f'Gender detection failed: {e}')
        return 'unknown'


def resolve_agent(contact: Contact) -> str:
    """Return 'janka' for female contacts, 'jakub' for everything else."""
    gender = contact.gender
    if gender == 'unknown' or not gender:
        # Detect and cache
        if contact.contact_name:
            gender = detect_gender(contact.contact_name)
            contact.gender = gender
            db.session.commit()
    return 'janka' if gender == 'female' else 'jakub'


def build_greeting(contact: Contact) -> str:
    """Return first name if available, otherwise club name."""
    if contact.contact_name and contact.contact_name.strip():
        first_name = contact.contact_name.strip().split()[0]
        return first_name
    return contact.club_name


def emails_sent_to_contact(contact_id) -> int:
    """Count outbound emails already sent to this contact."""
    return Email.query.filter_by(
        contact_id=contact_id,
        direction='outbound',
        is_sent=True,
    ).count()


def next_sequence_number(contact_id) -> int:
    """Return the next sequence number (1, 2, or 3). None if limit reached."""
    sent = emails_sent_to_contact(contact_id)
    if sent >= 3:
        return None
    return sent + 1


def generate_email_for_contact(contact: Contact, sequence_number: int = None) -> EmailQueue | None:
    """
    Generate an email for a contact and add it to email_queue (status=pending).
    Returns the EmailQueue item or None if contact should not receive more emails.
    """
    if contact.status == 'unsubscribed':
        logger.info(f'Skipping unsubscribed contact {contact.email}')
        return None

    if sequence_number is None:
        sequence_number = next_sequence_number(contact.id)

    if sequence_number is None:
        logger.info(f'Contact {contact.email} already received 3 emails, skipping')
        return None

    agent = resolve_agent(contact)
    greeting = build_greeting(contact)
    template = TEMPLATES.get((agent, sequence_number))
    if not template:
        logger.error(f'No template for agent={agent}, seq={sequence_number}')
        return None

    body = template.format(greeting=greeting)
    subject = SUBJECTS[sequence_number]

    queue_item = EmailQueue(
        contact_id=contact.id,
        generated_body=body,
        subject=subject,
        agent=agent,
        sequence_number=sequence_number,
        status='pending',
    )
    db.session.add(queue_item)
    db.session.commit()

    _log(agent, contact.id, 'email_queued', {
        'queue_id': str(queue_item.id),
        'sequence_number': sequence_number,
        'subject': subject,
    })

    return queue_item


def generate_batch(limit: int = None) -> int:
    """
    Generate emails for new contacts (sequence 1) up to daily limit.
    Returns count of emails generated.
    """
    if limit is None:
        daily_limit = int(Setting.get('daily_limit', 20))
        limit = _apply_warmup(daily_limit)

    # Contacts with status 'new' who have no queued/sent emails yet
    existing_contact_ids = db.session.query(EmailQueue.contact_id).filter(
        EmailQueue.status.in_(['pending', 'approved', 'sent'])
    ).subquery()

    contacts = Contact.query.filter(
        Contact.status == 'new',
        ~Contact.id.in_(existing_contact_ids),
    ).limit(limit).all()

    count = 0
    for contact in contacts:
        item = generate_email_for_contact(contact, sequence_number=1)
        if item:
            count += 1

    _log('system', None, 'batch_generated', {'count': count, 'limit': limit})
    return count


def generate_followups() -> int:
    """
    Generate follow-up emails for contacts who haven't replied
    and are due for their next follow-up.
    """
    from datetime import datetime, timedelta
    count = 0

    # Find contacts in 'contacted' status (not replied, not unsubscribed)
    contacts = Contact.query.filter(
        Contact.status == 'contacted',
    ).all()

    for contact in contacts:
        seq = next_sequence_number(contact.id)
        if seq is None:
            # Already sent 3, mark no_response
            contact.status = 'no_response'
            db.session.commit()
            continue

        # Find the last outbound email sent to this contact
        last_email = Email.query.filter_by(
            contact_id=contact.id,
            direction='outbound',
            is_sent=True,
        ).order_by(Email.sent_at.desc()).first()

        if not last_email or not last_email.sent_at:
            continue

        days_since = (datetime.utcnow() - last_email.sent_at).days
        required_days = 7 if seq == 2 else 14

        if days_since < required_days:
            continue

        # Check no pending/approved queue item exists
        pending = EmailQueue.query.filter_by(
            contact_id=contact.id,
            status='pending',
        ).first()
        if pending:
            continue

        item = generate_email_for_contact(contact, sequence_number=seq)
        if item:
            count += 1

    _log('system', None, 'followups_generated', {'count': count})
    return count


def _apply_warmup(daily_limit: int) -> int:
    """Reduce limit based on warmup schedule."""
    from datetime import datetime
    warmup_start = Setting.get('warmup_start_date', '')
    if not warmup_start:
        return min(daily_limit, 20)  # Default to warmup week 1

    try:
        start = datetime.strptime(warmup_start, '%Y-%m-%d')
        days_since = (datetime.utcnow() - start).days
        if days_since < 7:
            return min(daily_limit, 20)
        elif days_since < 14:
            return min(daily_limit, 50)
        else:
            return daily_limit
    except Exception:
        return min(daily_limit, 20)


def _log(agent, contact_id, action, details):
    try:
        log = AgentLog(
            action=action,
            agent=agent,
            contact_id=contact_id,
            details=details,
        )
        db.session.add(log)
        db.session.commit()
    except Exception as e:
        logger.error(f'Failed to write agent log: {e}')
