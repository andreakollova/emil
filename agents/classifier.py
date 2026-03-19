"""
Classifies incoming emails into: SIMPLE_REPLY, ESCALATE, SPAM, UNSUBSCRIBE.
"""
import os
import logging
from openai import OpenAI

logger = logging.getLogger(__name__)

CLASSIFICATION_PROMPT = """Klasifikuj tento email ako odpoveď na cold outreach pre Sportqo (slovenská platforma pre rezervácie tréningov).

Vráť PRESNE jedno z nasledujúcich slov (bez ďalšieho textu):
- SIMPLE_REPLY  — záujemca odpovedal priateľsky, kladne alebo neutrálne, agent môže odpovedať sám
- ESCALATE      — komplexná otázka, sťažnosť, obchodné podmienky, žiadosť o hovor, alebo niečo čo vyžaduje ľudskú pozornosť
- SPAM          — spam, irelevantná správa, automatická odpoveď (out-of-office atď.)
- UNSUBSCRIBE   — explicitná žiadosť o odhlásenie, "neposielajte", "odhláste ma", "nezaujíma ma"

Email:
Subject: {subject}
Body: {body}"""


def classify_email(subject: str, body: str) -> dict:
    """
    Returns dict with 'classification' and 'suggested_reply' (for ESCALATE).
    """
    try:
        client = OpenAI(api_key=os.environ['OPENAI_API_KEY'])

        resp = client.chat.completions.create(
            model='gpt-4o-mini',
            messages=[
                {
                    'role': 'user',
                    'content': CLASSIFICATION_PROMPT.format(
                        subject=subject or '',
                        body=(body or '')[:2000],
                    ),
                }
            ],
            max_tokens=10,
            temperature=0,
        )
        classification = resp.choices[0].message.content.strip().upper()
        if classification not in ('SIMPLE_REPLY', 'ESCALATE', 'SPAM', 'UNSUBSCRIBE'):
            classification = 'ESCALATE'  # Default to human review if unsure

        result = {'classification': classification, 'suggested_reply': None}

        if classification == 'ESCALATE':
            result['suggested_reply'] = generate_suggested_reply(subject, body)

        return result

    except Exception as e:
        logger.error(f'Email classification failed: {e}')
        return {'classification': 'ESCALATE', 'suggested_reply': None}


def generate_suggested_reply(subject: str, body: str) -> str:
    """Generate a suggested reply for escalated emails."""
    try:
        client = OpenAI(api_key=os.environ['OPENAI_API_KEY'])
        resp = client.chat.completions.create(
            model='gpt-4o',
            messages=[
                {
                    'role': 'system',
                    'content': (
                        'Si Jakub Baláž zo Sportqo. Napíš krátku, priateľskú odpoveď na tento email '
                        'v slovenčine. Max 5 viet. Prirodzený tón, bez salesového jazyka. '
                        'Podpíš sa: Jakub Baláž, tím Sportqo'
                    ),
                },
                {
                    'role': 'user',
                    'content': f'Subject: {subject}\n\n{body}',
                },
            ],
            max_tokens=300,
            temperature=0.7,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f'Suggested reply generation failed: {e}')
        return ''


def generate_simple_reply(original_subject: str, original_body: str, agent: str) -> str:
    """Generate an automatic simple reply."""
    try:
        client = OpenAI(api_key=os.environ['OPENAI_API_KEY'])

        if agent == 'janka':
            identity = 'Si Janka Hudáková zo Sportqo. Odpovedz ako žena (używaj ženský rod).'
            signature = 'Janka Hudáková\nSportqo\ntreningy@sportqo.com'
        else:
            identity = 'Si Jakub Baláž zo Sportqo.'
            signature = 'Jakub Baláž\ntím Sportqo\ntreningy@sportqo.com'

        resp = client.chat.completions.create(
            model='gpt-4o-mini',
            messages=[
                {
                    'role': 'system',
                    'content': (
                        f'{identity} Napíš krátku, priateľskú odpoveď na tento email v slovenčine. '
                        f'Max 4 vety. Prirodzený tón. Podpíš sa: {signature}'
                    ),
                },
                {
                    'role': 'user',
                    'content': f'Subject: {original_subject}\n\n{original_body}',
                },
            ],
            max_tokens=250,
            temperature=0.7,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f'Simple reply generation failed: {e}')
        return ''
