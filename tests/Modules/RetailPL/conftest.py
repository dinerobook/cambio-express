"""Driven as the default test store's Admin, with its Retail modules on
(see tests/Modules/Fuel/conftest.py)."""
import pytest

from tests._modules import turn_on_retail


@pytest.fixture(autouse=True)
def _retail_on(test_store_id):
    turn_on_retail(test_store_id)
