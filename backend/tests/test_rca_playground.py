"""REQ-033. Read-only checks of a generated day. Set TEST_RCA_DATE to enable."""

import json
import os
from datetime import date
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from app.core.config import get_settings

DAY = os.getenv("TEST_RCA_DATE")
pytestmark = pytest.mark.skipif(not DAY, reason="requires a generated RCA day")


async def test_rca_day():
    day = date.fromisoformat(DAY)
    url = make_url(get_settings().database_url).set(
        drivername="postgresql", database="payment_rca"
    )
    conn = await asyncpg.connect(url.render_as_string(hide_password=False))
    try:
        async with conn.transaction(readonly=True):
            await conn.execute("SET LOCAL TIME ZONE 'Asia/Kolkata'")
            folder = Path(__file__).resolve().parents[1] / "rca" / "reports"
            report = json.loads((folder / f"{day}.json").read_text())
            questions = json.loads((folder / f"{day}.questions.json").read_text())
            assert len(set(questions)) == 28
            assert len(report["incidents"]) == 24
            for a in report["incidents"]:
                trace = await conn.fetchrow(
                    "SELECT service,message FROM trace_details WHERE id=$1",
                    a["sample_id"],
                )
                assert trace["service"] == a["service"]
                assert trace["message"] == a["evidence"]
                assert a["root_cause"] not in str(questions)
            for window in report["control_windows_ist"]:
                start, end = window.split(" to ")
                assert await conn.fetchval(
                    """SELECT bool_and(health='HEALTHY') FROM system_health
                    WHERE bucket>=($1::text)::timestamptz AND bucket<($2::text)::timestamptz""",
                    f"{day} {start}",
                    f"{day} {end}",
                )
            assert (
                await conn.fetchval(
                    """SELECT count(*) FROM transactions
                WHERE created_at >= $1::date AND created_at < $1::date+1""",
                    day,
                )
                == 864000
            )
            # Every boundary belongs to exactly one slab for all eight plan/method pairs.
            matches = await conn.fetch("""
                SELECT plan_id,method_id,amount,count(*) AS n
                FROM charge_slabs CROSS JOIN
                unnest(ARRAY[0,99999,100000,999999,1000000,10000000000]) amount
                WHERE amount>=min_paise AND amount<end_paise
                GROUP BY 1,2,3""")
            assert len(matches) == 48 and all(row["n"] == 1 for row in matches)
    finally:
        await conn.close()
