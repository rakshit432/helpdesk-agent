"""MCP server: the only way the agent reaches employee data.

It logs in to Postgres as `helpdesk_agent`. Every query first sets
app.requester, and row-level security decides which rows come back.
"""
import os
from typing import Literal

import psycopg
from mcp.server import MCPServer
from psycopg.rows import dict_row

mcp = MCPServer("helpdesk-hr-db")
NOT_VISIBLE = {"error": "No record you are allowed to see. Employees can only see their own "
                        "records. HR can see everyone's."}


def query(requester_id: str, sql: str, params: tuple) -> list[dict]:
    with psycopg.connect(os.environ["AGENT_DATABASE_URL"], row_factory=dict_row) as conn:
        # `true` limits the setting to this transaction.
        conn.execute("SELECT set_config('app.requester', %s, true)", (requester_id,))
        rows = conn.execute(sql, params).fetchall()
    return [{k: v if isinstance(v, (int, str, type(None))) else str(v) for k, v in r.items()}
            for r in rows]


@mcp.tool()
def get_leave_balance(requester_id: str, employee_id: str = "") -> dict:
    """Leave days entitled, used and remaining. Leave employee_id empty for the signed-in user."""
    target = (employee_id or requester_id).upper()
    rows = query(requester_id, """SELECT leave_type, trim_scale(entitled)::text AS entitled,
        trim_scale(used)::text AS used, trim_scale(entitled - used)::text AS remaining
        FROM leave_balances WHERE employee_id = %s ORDER BY leave_type""", (target,))
    return {"employee_id": target, "balances": rows} if rows else NOT_VISIBLE


@mcp.tool()
def get_employee_profile(requester_id: str, employee_id: str = "") -> dict:
    """Name, department, location, manager and joining date. Empty employee_id = signed-in user."""
    rows = query(requester_id, """SELECT id, name, department, location, manager, joined_on, work_email
        FROM employees WHERE id = %s""", ((employee_id or requester_id).upper(),))
    return rows[0] if rows else NOT_VISIBLE


@mcp.tool()
def get_assigned_assets(requester_id: str, employee_id: str = "") -> dict:
    """Company devices and the date each laptop is due for replacement. Empty employee_id = signed-in user."""
    target = (employee_id or requester_id).upper()
    rows = query(requester_id, """SELECT tag, kind, model, issued_on,
        CASE WHEN kind = 'laptop' THEN (issued_on + interval '36 months')::date END AS refresh_due
        FROM assets WHERE employee_id = %s ORDER BY tag""", (target,))
    return {"employee_id": target, "assets": rows} if rows else NOT_VISIBLE


@mcp.tool()
def list_tickets(requester_id: str) -> dict:
    """The signed-in user's own helpdesk tickets and their status."""
    return {"tickets": query(requester_id, """SELECT id, category, priority, subject, status
        FROM tickets WHERE employee_id = %s ORDER BY id DESC LIMIT 10""", (requester_id,))}


@mcp.tool()
def create_ticket(requester_id: str, subject: str, description: str, category: Literal["HR", "IT"],
                  priority: Literal["low", "medium", "high"] = "medium") -> dict:
    """Create a helpdesk ticket for the signed-in user. Use only when they ask for a ticket."""
    return query(requester_id, """INSERT INTO tickets (employee_id, category, priority, subject, description)
        VALUES (%s,%s,%s,%s,%s) RETURNING id, category, priority, subject, status""",
                 (requester_id, category, priority, subject[:120], description[:2000]))[0]


if __name__ == "__main__":
    mcp.run()
