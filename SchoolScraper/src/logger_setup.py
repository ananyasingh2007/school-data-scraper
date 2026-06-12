"""
logger_setup.py
---------------
Centralised logging configuration for the school scraper.
Creates both a console handler and a rotating file handler.
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from datetime import datetime


def setup_logger(name: str, logs_dir: str = "logs", level: int = logging.INFO) -> logging.Logger:
    """
    Set up and return a logger with console + rotating file handlers.

    Args:
        name:     Logger name (usually __name__ of the calling module).
        logs_dir: Directory where log files are stored.
        level:    Logging level (default INFO).

    Returns:
        Configured logging.Logger instance.
    """
    os.makedirs(logs_dir, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Avoid adding duplicate handlers on repeated imports
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

    # Rotating file handler (5 MB max, keep 5 backups)
    log_filename = os.path.join(
        logs_dir, f"school_scraper_{datetime.now().strftime('%Y%m%d')}.log"
    )
    file_handler = RotatingFileHandler(
        log_filename, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    return logger
