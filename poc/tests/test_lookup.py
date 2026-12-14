"""Read-only lookup is held to contracts/tools.yaml and the session identity."""
import pytest

from assist.context import Session
from assist.lookup import Lookup, ToolRefused, order_template

R1001 = Session("R-1001", "al-nour", "Al-Nour", "c-test")


@pytest.fixture
def lookup(settings):
    return Lookup(settings.tools_yaml, settings.orders_db)


def test_own_order_is_found(lookup):
    row = lookup.call("get_order_status", {"order_id": "O-5531"}, R1001)
    assert row["status"] == "out_for_delivery"


def test_other_retailers_order_looks_like_a_missing_one(lookup):
    other = lookup.call("get_order_status", {"order_id": "O-9001"}, R1001)  # belongs to R-2002
    missing = lookup.call("get_order_status", {"order_id": "O-0000"}, R1001)
    assert other is None and missing is None
    assert order_template("O-9001", other) == order_template("O-9001", missing)


def test_retailer_id_cannot_be_passed_as_an_argument(lookup):
    with pytest.raises(ToolRefused, match="bad arguments"):
        lookup.call("get_order_status", {"order_id": "O-9001", "retailer_id": "R-2002"}, R1001)


def test_disabled_and_unknown_tools_are_refused(lookup):
    with pytest.raises(ToolRefused, match="disabled"):
        lookup.call("draft_reorder", {"source_order_id": "O-5502"}, R1001)
    with pytest.raises(ToolRefused, match="not in contracts"):
        lookup.call("delete_order", {"order_id": "O-5531"}, R1001)
