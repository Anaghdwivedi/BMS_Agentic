"""
Shared pytest fixtures for BMS test suite.
"""
import os
import pytest
from fastapi.testclient import TestClient

# Open-access mode — no auth token required during tests
os.environ.setdefault("BMS_API_KEY", "")


@pytest.fixture(scope="session")
def client():
    from app.api.server import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def sample_tender_text():
    return (
        "NOTICE INVITING TENDER\n"
        "Project Title: Supply and Installation of Solar Power Plant\n"
        "Scope of Work: Supply, install, and commission 100 kW solar panels "
        "at government building.\n"
        "Eligibility: Minimum 5 years experience in solar energy projects. "
        "ISO 9001 certification required.\n"
        "Technical Requirements: Panels must have 22% efficiency. "
        "Warranty of 25 years.\n"
        "Timeline: Work to be completed within 90 days of award.\n"
        "Budget: Estimated cost INR 1.2 Crores.\n"
        "Special Conditions: Compliance with MNRE guidelines mandatory."
    )
