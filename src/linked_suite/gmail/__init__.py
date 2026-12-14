"""Gmail ingestion and smart email-to-post parsing package."""

from linked_suite.gmail.fetcher import GmailFetcher
from linked_suite.gmail.parser import EmailPostParser

__all__ = ["GmailFetcher", "EmailPostParser"]
