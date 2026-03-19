"""
Background worker entry point — runs on Render as a separate service.
Handles IMAP listening and scheduled jobs.
"""
import os
import logging
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)

from app import app
from services.scheduler import run_worker

if __name__ == '__main__':
    run_worker(app)
