import uuid

import pytest
from fastapi.testclient import TestClient

from api import idempotency
from api.app import create_app


@pytest.fixture
def client():
    idempotency.reset()
    return TestClient(create_app(), raise_server_exceptions=False)


@pytest.fixture
def patient_id():
    return str(uuid.uuid4())
