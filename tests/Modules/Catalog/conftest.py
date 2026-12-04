"""Retail routes are driven as the default test store's Admin. That
store is msb_hybrid, whose Retail modules are off, and the Admin
follows the store's modules (api/Core/Permissions/admin_modules.py),
so every test here starts with lottery, day close and the price book
on for it."""
import pytest

from tests._modules import turn_on_retail


@pytest.fixture(autouse=True)
def _retail_on(test_store_id):
    turn_on_retail(test_store_id)
