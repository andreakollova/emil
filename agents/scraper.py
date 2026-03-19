"""
Scraper agent — finds sports clubs and trainers in Slovakia via SerpAPI,
then scrapes individual pages for email addresses.
"""
import os
import re
import logging
import requests
from bs4 import BeautifulSoup
from serpapi import GoogleSearch
from models.database import db, Contact, ScrapedSite, AgentLog, now_utc

logger = logging.getLogger(__name__)

SEARCH_QUERIES = [
    "futbalový klub Slovensko email kontakt",
    "tréner joga Bratislava kontakt email",
    "tréner fitness Košice email",
    "basketbalový klub Slovensko email",
    "tenisový klub Slovensko kontakt",
    "plavecký klub Slovensko email",
    "atletický klub Slovensko kontakt",
    "volejbalový klub Slovensko email",
    "bojové umenia klub Slovensko kontakt email",
    "tanečná škola Slovensko email",
    "pilates tréner Bratislava email",
    "crossfit klub Slovensko kontakt",
    "športový klub Slovakia obchodné podmienky email",
    "tréner osobný Slovensko email kontakt",
    "cyklistický klub Slovensko email",
    "karate klub Slovensko kontakt",
    "box klub Slovensko email",
    "horolezecký klub Slovensko kontakt",
    "tréner beh Bratislava email",
    "aqua aerobik Slovensko kontakt email",
]

CONTACT_PAGE_PATHS = [
    '/kontakt', '/kontakty', '/contact', '/about',
    '/obchodne-podmienky', '/gdpr', '/o-nas',
    '/about-us', '/info',
]

EMAIL_REGEX = re.compile(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}')
EXCLUDED_DOMAINS = {'example.com', 'sentry.io', 'w3.org', 'schema.org', 'google.com'}
HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/120.0.0.0 Safari/537.36'
    )
}


def extract_emails_from_html(html: str) -> list[str]:
    emails = EMAIL_REGEX.findall(html)
    filtered = []
    for email in emails:
        domain = email.split('@')[1].lower()
        if domain not in EXCLUDED_DOMAINS and not domain.endswith('.png') \
                and not domain.endswith('.jpg') and len(email) < 100:
            filtered.append(email.lower())
    return list(set(filtered))


def fetch_page(url: str, timeout: int = 8) -> str | None:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        logger.debug(f'Failed to fetch {url}: {e}')
    return None


def find_email_on_site(base_url: str) -> str | None:
    """Try to find an email on the main page and common subpages."""
    base_url = base_url.rstrip('/')

    # Try main page first
    html = fetch_page(base_url)
    if html:
        emails = extract_emails_from_html(html)
        if emails:
            return emails[0]

    # Try contact subpages
    for path in CONTACT_PAGE_PATHS:
        html = fetch_page(f'{base_url}{path}')
        if html:
            emails = extract_emails_from_html(html)
            if emails:
                return emails[0]

    return None


def extract_site_info(result: dict) -> dict:
    """Extract useful info from a SerpAPI result."""
    return {
        'url': result.get('link', ''),
        'title': result.get('title', ''),
        'snippet': result.get('snippet', ''),
    }


def parse_club_info(title: str, snippet: str, query: str) -> dict:
    """Heuristically extract club_name, sport, city from title/snippet."""
    # Sport detection from query
    sport = 'Šport'
    sport_keywords = {
        'futbal': 'Futbal', 'tenis': 'Tenis', 'plávanie': 'Plávanie',
        'basketbal': 'Basketbal', 'volejbal': 'Volejbal', 'atletika': 'Atletika',
        'joga': 'Joga', 'fitness': 'Fitness', 'crossfit': 'CrossFit',
        'pilates': 'Pilates', 'tanec': 'Tanec', 'karate': 'Karate',
        'box': 'Box', 'cyklistika': 'Cyklistika', 'horolezec': 'Horolezectvo',
        'beh': 'Beh', 'aqua': 'Aqua aerobik', 'bojové': 'Bojové umenia',
    }
    for kw, label in sport_keywords.items():
        if kw in query.lower() or kw in title.lower():
            sport = label
            break

    # City detection
    cities = [
        'Bratislava', 'Košice', 'Prešov', 'Žilina', 'Nitra', 'Banská Bystrica',
        'Trnava', 'Trenčín', 'Martin', 'Poprad', 'Zvolen', 'Piešťany', 'Michalovce',
    ]
    city = 'Slovensko'
    for c in cities:
        if c.lower() in title.lower() or c.lower() in snippet.lower() or c.lower() in query.lower():
            city = c
            break

    club_name = title.split('|')[0].split('-')[0].strip() or title[:80]

    return {'club_name': club_name, 'sport': sport, 'city': city}


def already_scraped(url: str) -> bool:
    return ScrapedSite.query.filter_by(url=url).first() is not None


def already_contact(email: str) -> bool:
    return Contact.query.filter_by(email=email).first() is not None


def scrape_slovensko(country: str = 'Slovensko', max_queries: int = None) -> dict:
    """
    Main scraper function. Searches SerpAPI for Slovak sports clubs/trainers,
    scrapes their sites for emails, saves to scraped_sites table.
    Returns stats dict.
    """
    api_key = os.environ.get('SERPAPI_KEY')
    if not api_key:
        raise ValueError('SERPAPI_KEY not set')

    queries = SEARCH_QUERIES[:max_queries] if max_queries else SEARCH_QUERIES
    stats = {'queries': 0, 'sites_found': 0, 'emails_found': 0, 'new_contacts': 0, 'errors': 0}

    for query in queries:
        try:
            search = GoogleSearch({
                'q': query,
                'hl': 'sk',
                'gl': 'sk',
                'num': 10,
                'api_key': api_key,
            })
            results = search.get_dict()
            organic = results.get('organic_results', [])
            stats['queries'] += 1

            for result in organic:
                info = extract_site_info(result)
                url = info['url']
                if not url or already_scraped(url):
                    continue

                club_info = parse_club_info(info['title'], info['snippet'], query)
                email = find_email_on_site(url)
                stats['sites_found'] += 1

                site = ScrapedSite(
                    url=url,
                    club_name=club_info['club_name'],
                    sport=club_info['sport'],
                    city=club_info['city'],
                    country=country,
                    email_found=email,
                    added_to_contacts=False,
                )
                db.session.add(site)
                db.session.commit()

                if email:
                    stats['emails_found'] += 1
                    if not already_contact(email):
                        contact = Contact(
                            club_name=club_info['club_name'],
                            sport=club_info['sport'],
                            city=club_info['city'],
                            country=country,
                            email=email,
                            source_url=url,
                            status='new',
                        )
                        db.session.add(contact)
                        site.added_to_contacts = True
                        db.session.commit()
                        stats['new_contacts'] += 1

        except Exception as e:
            logger.error(f'Scraper error for query "{query}": {e}')
            stats['errors'] += 1
            continue

    _log_scraper_run(stats)
    return stats


def add_scraped_site_to_contacts(site_id: str) -> Contact | None:
    """Manually add a scraped site to contacts (from dashboard)."""
    site = ScrapedSite.query.get(site_id)
    if not site or not site.email_found:
        return None
    if already_contact(site.email_found):
        return Contact.query.filter_by(email=site.email_found).first()

    contact = Contact(
        club_name=site.club_name,
        sport=site.sport,
        city=site.city,
        country=site.country,
        email=site.email_found,
        source_url=site.url,
        status='new',
    )
    db.session.add(contact)
    site.added_to_contacts = True
    db.session.commit()
    return contact


def _log_scraper_run(stats: dict):
    try:
        log = AgentLog(
            action='scraper_run',
            agent='scraper',
            details=stats,
        )
        db.session.add(log)
        db.session.commit()
    except Exception as e:
        logger.error(f'Failed to log scraper run: {e}')
