"""Read-only lookup, held to contracts/tools.yaml.

A tool runs only if the contract lists it, it is enabled, and its identity comes from the session
token. Arguments are checked against the input schema, so a retailer id cannot be passed in.
Another retailer's order looks exactly like a missing one.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import yaml


class ToolRefused(RuntimeError):
    pass


class Lookup:
    def __init__(self, tools_yaml: Path, orders_db: Path):
        contract = yaml.safe_load(tools_yaml.read_text())
        self.tools = {t["name"]: t for t in contract["tools"]}
        self.conn = sqlite3.connect(orders_db, check_same_thread=False)
        self.handlers = {"get_order_status": self._get_order_status}

    def retailer(self, retailer_id: str) -> tuple[str, str] | None:
        """(distributor_id, distributor_name) for a retailer, used to build the session."""
        row = self.conn.execute("SELECT distributor_id, distributor_name FROM retailers WHERE retailer_id = ?",
                                (retailer_id,)).fetchone()
        return (row[0], row[1]) if row else None

    def check(self, name: str, args: dict) -> dict:
        tool = self.tools.get(name)
        if tool is None:
            raise ToolRefused(f"{name}: not in contracts/tools.yaml")
        if not tool.get("enabled"):
            raise ToolRefused(f"{name}: disabled in the contract")
        if tool.get("identity_source") != "session_token":
            raise ToolRefused(f"{name}: identity must come from the session token")
        schema = tool["input_schema"]
        extra = set(args) - set(schema.get("properties", {}))
        missing = set(schema.get("required", [])) - set(args)
        if extra or missing:
            raise ToolRefused(f"{name}: bad arguments (extra {sorted(extra)}, missing {sorted(missing)})")
        return tool

    def call(self, name: str, args: dict, session) -> dict | None:
        """session is the only source of the retailer id. Returns one row, or None for not found."""
        self.check(name, args)
        handler = self.handlers.get(name)
        if handler is None:
            raise ToolRefused(f"{name}: no read-only handler in this PoC")
        return handler(args, session.retailer_id)

    def _get_order_status(self, args: dict, retailer_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT order_id, status, expected_delivery FROM orders WHERE order_id = ? AND retailer_id = ?",
            (args["order_id"].upper(), retailer_id),
        ).fetchone()
        if row is None:
            return None
        return {"order_id": row[0], "status": row[1], "expected_delivery": row[2]}


STATUS_TEXT = {
    "placed": "placed and waiting for the distributor to confirm",
    "confirmed": "confirmed by the distributor",
    "out_for_delivery": "out for delivery",
    "delivered": "delivered",
    "cancelled": "cancelled",
}


def order_template(order_id: str | None, row: dict | None) -> str:
    """Answer from a template with slots. No model writes this text (P1)."""
    if not order_id:
        return "Which order do you mean? Send the order number from the Orders page."
    if row is None:
        return f"I couldn't find order {order_id} on your account. Please check the number."
    text = f"Order {row['order_id']} is {STATUS_TEXT.get(row['status'], row['status'])}."
    if row["status"] not in ("delivered", "cancelled") and row.get("expected_delivery"):
        text += f" Expected delivery: {row['expected_delivery']}."
    return text
