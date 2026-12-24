"""Standalone P-Pay fixture generator. From backend: python rca/generate.py 2026-12-22."""

import argparse
import asyncio
import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import asyncpg
from dotenv import dotenv_values
from scenarios import SCENARIOS
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent
DB = "payment_rca"
DAY_SIZE = 864000


def sql(file):
    return (ROOT / file).read_text(encoding="utf-8")


def dsn(database):
    import os

    raw = (
        os.getenv("DATABASE_URL")
        or dotenv_values(ROOT.parent / ".env").get("DATABASE_URL")
        or dotenv_values(ROOT.parent.parent / ".env").get("DATABASE_URL")
    )
    if not raw:
        raise ValueError("Set DATABASE_URL in the backend or root .env")
    url = make_url(raw)
    if url.get_backend_name() != "postgresql" or url.host not in (
        "localhost",
        "127.0.0.1",
        "::1",
        "postgres",
    ):
        raise ValueError("The playground only accepts a local PostgreSQL connection")
    return url.set(drivername="postgresql", database=database).render_as_string(
        hide_password=False
    )


async def connect():
    admin = await asyncpg.connect(dsn("postgres"))
    try:
        await admin.execute("SELECT pg_advisory_lock(hashtext('payment_rca_setup'))")
        if not await admin.fetchval(
            "SELECT EXISTS(SELECT FROM pg_database WHERE datname=$1)", DB
        ):
            await admin.execute("CREATE DATABASE payment_rca")
        conn = await asyncpg.connect(dsn(DB))
        try:
            await conn.execute("SET search_path=public; SET TIME ZONE 'Asia/Kolkata'")
            if not await conn.fetchval(
                "SELECT to_regclass('playground_version') IS NOT NULL"
            ):
                if await conn.fetchval(
                    "SELECT EXISTS(SELECT FROM pg_tables WHERE schemaname='public')"
                ):
                    raise RuntimeError(
                        "Refusing to initialize an unrelated payment_rca database"
                    )
                async with conn.transaction():
                    await conn.execute(sql("schema.sql"))
                    await conn.execute(sql("seed.sql"))
            if await conn.fetchval("SELECT version FROM playground_version") != 1:
                raise RuntimeError("Unexpected playground version")
        except BaseException:
            await conn.close()
            raise
        return conn
    finally:
        await admin.close()


async def verify(conn, day):
    hours = await conn.fetch(
        """
        WITH seconds AS (
         SELECT date_trunc('second',created_at) AS ts,count(*) AS tps FROM transactions
         WHERE created_at >= $1::date AND created_at < $1::date+1 GROUP BY 1
        )
        SELECT extract(hour FROM ts) AS hour, count(*) AS seconds,sum(tps) AS n,
           bool_and(CASE WHEN extract(minute FROM ts) BETWEEN 30 AND 34 THEN tps=50
                    ELSE tps IN (6,7) END) AS valid
        FROM seconds GROUP BY 1""",
        day,
    )
    if len(hours) != 24 or not all(
        h["seconds"] == 3600 and h["n"] == 36000 and h["valid"] for h in hours
    ):
        raise RuntimeError("Hourly throughput verification failed")
    counts = await conn.fetchrow(
        """
        SELECT (SELECT sum(requests) FROM api_metrics WHERE bucket >= $1::date AND bucket<$1::date+1) AS requests,
        (SELECT count(*) FROM system_health WHERE bucket >= $1::date AND bucket<$1::date+1) AS checks""",
        day,
    )
    if counts["requests"] != DAY_SIZE or counts["checks"] != 1440 * 12:
        raise RuntimeError("Incomplete telemetry")
    audit = await conn.fetchrow(sql("audit.sql"))
    if audit["payments"] != DAY_SIZE or audit["inconsistent"]:
        raise RuntimeError(f"Routing, instrument or fee mismatch: {dict(audit)}")
    print(dict(audit), flush=True)
    rows = await conn.fetch(sql("verify.sql"))
    if len(rows) != 24:
        raise RuntimeError("Missing incident windows")
    answers = []
    for row in rows:
        hr = row["hr"]
        spec = SCENARIOS[hr]
        expected = (row["population"] * spec.pct + 50) // 100
        if expected == 0 or row["verified"] != expected or row["affected"] != expected:
            raise RuntimeError(
                f"Incident {hr} has inconsistent traces: {dict(row)} expected {expected}"
            )
        base = datetime.combine(day, datetime.min.time()) + timedelta(hours=hr)
        start = base + timedelta(minutes=spec.start)
        stop = base + timedelta(minutes=spec.stop)
        answers.append(
            {
                **dict(row),
                "start_ist": start.isoformat(),
                "end_exclusive_ist": stop.isoformat(),
                "dimension": spec.dimension,
                "target": spec.target,
                "target_pct": spec.pct,
                "observed_pct": round(100 * expected / row["population"], 2),
                "symptom": spec.error,
                "metric": spec.metric,
                "reading": spec.reading,
                "evidence": spec.log,
                "root_cause": spec.cause,
            }
        )
    return answers


def write_report(day, answers):
    folder = ROOT / "reports"
    folder.mkdir(exist_ok=True)
    report = {
        "date": str(day),
        "timezone": "Asia/Kolkata",
        "transactions": DAY_SIZE,
        "average_tps": 10,
        "peak_tps": 50,
        "peak_minutes": "30-34 each hour",
        "incidents": answers,
    }
    lines = [
        f"# Payment RCA answer key for {day}",
        "",
        "864,000 transactions | 10 TPS average | 50 TPS from :30 through :34 every hour.",
        "All times are IST. Windows exclude the end time. Rates use the affected segment as denominator.",
        "The last window ends at midnight the following day. All figures are synthetic.",
        "",
    ]
    questions = []
    for a in answers:
        window = a["start_ist"][11:16] + " to " + a["end_exclusive_ist"][11:16]
        questions.append(question(day, window))
        lines.extend(
            [
                f"## {window} IST | {a['service']} | {a['symptom']}",
                "",
                f"**Ask** What changed in payment processing between {window} IST on {day}? Identify the affected segment and support your diagnosis with a trace and a metric.",
                "",
                f"**Expected diagnosis** {a['root_cause']}",
                "",
                f"- Segment {a['dimension']} = {a['target']} | {a['affected']:,} of {a['population']:,} affected ({a['observed_pct']}%)",
                f"- Failed {a['failed']:,} | Pending {a['pending']:,} | p95 {a['p95_ms']:,} ms",
                f"- Health signal {a['metric']} = {a['reading']}",
                f"- Log evidence `{a['evidence']}`",
                f"- Sample transaction `{a['sample_id']}` | Verified matching traces {a['verified']:,}",
                "",
            ]
        )
    # Include quiet windows, including a healthy 50 TPS peak. Do not label
    # questions as positive/negative in the file presented to the agent.
    controls = ["00:30 to 00:35", "03:40 to 03:58", "10:02 to 10:17", "22:00 to 22:20"]
    report["control_windows_ist"] = controls
    lines.extend(
        [
            "## Healthy comparison windows",
            "",
            ", ".join(controls),
            "These have no injected incident. Normal issuer declines can still occur.",
        ]
    )
    questions.extend(question(day, window) for window in controls)
    random.Random(day.toordinal()).shuffle(questions)
    for extension, data in [
        ("json", json.dumps(report, indent=2)),
        ("md", "\n".join(lines)),
        ("questions.json", json.dumps(questions, indent=2)),
    ]:
        path = folder / f"{day}.{extension}"
        tmp = path.with_suffix("." + extension + ".tmp")
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(path)
        print(path)


def question(day, window):
    return (
        f"Investigate payments on {day} during {window} IST (end exclusive). "
        "Is there evidence of an incident? Compare against a healthy baseline. "
        "If so, identify the affected segment, quantify the impact and cite a "
        "transaction trace and a health metric. Distinguish facts from hypotheses."
    )


async def run(day):
    if not date(2000, 1, 1) <= day < date(2200, 1, 1):
        raise ValueError("Choose a date between 2000 and 2199")
    conn = await connect()
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext('payment_rca_generate'))"
            )
            await conn.execute(sql("fixture.sql"))
            await conn.execute("INSERT INTO run_day VALUES ($1)", day)
            await conn.copy_records_to_table(
                "incidents", records=[(h, *s[:-1]) for h, s in enumerate(SCENARIOS)]
            )
            seed = day.toordinal()
            if await conn.fetchval(
                "SELECT EXISTS(SELECT FROM simulation_days WHERE business_date=$1)", day
            ):
                print("Already populated. Rechecking stored evidence only.", flush=True)
            else:
                await conn.execute(
                    "INSERT INTO simulation_days(business_date,seed) VALUES ($1,$2)",
                    day,
                    seed,
                )
                await conn.execute("SELECT setseed($1)", seed / 1000000)
                print(
                    f"Generating {DAY_SIZE:,} transactions for {day} IST in {DB}",
                    flush=True,
                )
                await conn.execute(sql("generate.sql"))
            print("Checking every second and incident evidence...", flush=True)
            answers = await verify(conn, day)
        write_report(day, answers)
        print(f"Verified {DAY_SIZE:,} transactions and {len(answers)} incidents.")
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("date", type=date.fromisoformat, help="IST date YYYY-MM-DD")
    asyncio.run(run(parser.parse_args().date))
