"""Studio. All timestamps of web events are Unix milliseconds. Money in kopecks."""

import json, os, sqlite3, sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path

MSK = timezone(timedelta(hours=3))
WINDOW = 30 * 86400000


def cents(value):
    return int(Decimal(str(value)).quantize(Decimal(".01")) * 100)


def millis(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not t.tzinfo:
        raise ValueError("Timezone required")
    return int(t.timestamp() * 1000)


def database(memory=False):
    if not memory:
        os.umask(0o077)
        Path("private").mkdir(exist_ok=True)
    db = sqlite3.connect(":memory:" if memory else "private/studio.sqlite", timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript("""
    create table if not exists stage_labels(id text primary key, name text not null);
    create table if not exists events(id text primary key, payload text not null);
    create index if not exists visitor_time on events(json_extract(payload,'$.visitor'),json_extract(payload,'$.at'))
        where json_extract(payload,'$.kind')='visit';
    create index if not exists visit_date on events(json_extract(payload,'$.at'))
        where json_extract(payload,'$.kind')='visit';
    create index if not exists server_events on events(json_extract(payload,'$.kind'))
        where json_extract(payload,'$.kind') in ('deal_linked','received','inquiry');
    create table if not exists cost_history(day text,campaign text,amount integer,clicks integer,replaced_utc text);
    create table if not exists deals(id text primary key, created text, contact text, stage text,
        amount integer, request text, repeat integer, channel text, modified text);
    create table if not exists history as select * from deals where 0;
    create unique index if not exists version on history(id,modified,stage,amount,request,contact,channel,repeat);
    create table if not exists cost(day text,campaign text,amount integer,clicks integer,primary key(day,campaign));
    create table if not exists metrika(counter text,visit text,client text,stamp text,primary key(counter,visit));
    create table if not exists runs(source text,finished_utc text);
    """)
    return db


def ingest(db, rows):
    with db:
        for e in rows:
            if (
                e["project"] != "studio"
                or not e["eventId"]
                or not isinstance(e["at"], int)
            ):
                raise ValueError("Invalid event")
            kind = e["kind"]
            if e["producer"] == "external":
                if (
                    kind != "inquiry"
                    or not e["dealId"]
                    or e["channel"]
                    not in ("mango", "avito", "chatapp", "telegram", "email", "offline")
                ):
                    raise ValueError("Invalid inquiry")
            elif e["producer"] == "backend":
                if kind not in ("received", "deal_linked"):
                    raise ValueError(kind)
            elif e["producer"] != "browser" or kind not in (
                "visit",
                "page_view",
                "submit_attempt",
                "contact_click",
                "navigation_click",
            ):
                raise ValueError(kind)
            payload = json.dumps(e, sort_keys=True, ensure_ascii=False)
            key = e["producer"] + ":" + e["eventId"]
            cur = db.execute("insert or ignore into events values(?,?)", (key, payload))
            if (
                not cur.rowcount
                and db.execute(
                    "select payload from events where id=?", (key,)
                ).fetchone()[0]
                != payload
            ):
                raise ValueError("Conflicting event ID: " + key)
        db.execute("insert into runs values('events',datetime('now'))")


def touch(e):
    p = e.get("props", {})
    s = p.get("utm_source", "").lower()
    m = p.get("utm_medium", "").lower()
    if not s:
        if p.get("yclid"):
            return ("yandex", "cpc", p.get("campaign_id", ""))
        host = p.get("referrer", "")
        return (
            (host, "referral", "")
            if host and host != "studio.pnhd.ru"
            else ("unknown", "", "")
        )
    return s, m, p.get("campaign_id") or p.get("utm_campaign", "")


def paid(t):
    return t[1] in ("cpc", "paid", "ppc", "paid_social", "cpm")


def attribution(db, stages):

    by_id = defaultdict(list)
    by_request = defaultdict(list)
    deals = list(db.execute("select * from deals order by julianday(created),id"))
    request_deals = defaultdict(set)
    for d in deals:
        if d["request"]:
            request_deals[d["request"]].add(d["id"])
    for row in db.execute(
        "select payload from events where json_extract(payload,'$.kind') in ('deal_linked','received','inquiry')"
    ):
        e = json.loads(row[0])

        if e["kind"] in ("deal_linked", "inquiry"):
            by_id[str(e["dealId"])].append(e)
        if e["kind"] in ("deal_linked", "received") and e.get("requestId"):
            by_request[e["requestId"]].append(e)
    first = {}
    purchase = {}
    journeys = defaultdict(dict)
    for d in deals:
        key = d["request"]
        matches = by_id[d["id"]]
        if not matches and key:
            matches = [e for e in by_request[key] if e["kind"] == "received"]
        conflict = (
            len(matches) > 1
            or len(request_deals.get(key, ())) > 1
            or any(
                str(e.get("dealId") or d["id"]) != d["id"]
                for e in by_request.get(key, ())
            )
            or any(
                key and e.get("requestId") and e["requestId"] != key for e in matches
            )
        )
        event = matches[0] if matches and not conflict else {}
        end = event.get("at", millis(d["created"]))
        timeline = []
        if event.get("visitor"):
            timeline = [
                json.loads(r[0])
                for r in db.execute(
                    """select payload from events
                where json_extract(payload,'$.kind')='visit' and json_extract(payload,'$.visitor')=?
                and json_extract(payload,'$.at') between ? and ? order by json_extract(payload,'$.at'),id""",
                    (event["visitor"], end - WINDOW, end),
                )
            ]
        if event.get("kind") == "inquiry" and event.get("props", {}).get("utm_source"):
            timeline.append(event)
        timeline.sort(key=lambda e: e["at"])
        current = touch(timeline[0]) if timeline else ("unknown", "", "")
        credit = current
        reason = (
            "conflict"
            if conflict
            else "first_touch"
            if timeline
            else "no_touch"
            if event
            else "no_link"
        )
        person = d["contact"]
        if person and person != "0":
            if (
                person in first
                and not conflict
                and not any(paid(touch(t)) for t in timeline)
            ):
                if first[person][0] != "unknown":
                    credit, reason = first[person], "original_customer"
            if person not in first:
                first[person] = (
                    ("unknown", "", "") if d["repeat"] or conflict else current
                )
        day = (
            datetime.fromtimestamp(millis(d["created"]) / 1000, MSK).date().isoformat()
        )
        cohort = None
        status = "unpaid"
        path = [touch(e) for e in timeline]
        if person and person != "0":
            # Join previously confirmed enquiries on this contact, deduplicating
            # overlapping visitor windows before the first purchase.
            if person not in purchase:
                journey = journeys[person]
                for e in timeline:
                    journey[(e["producer"], e["eventId"])] = (e["at"], touch(e))
            if d["stage"] in stages:
                if person not in purchase:
                    purchase[person] = None if d["repeat"] else d["id"]
                    path = [
                        value
                        for ts, value in sorted(
                            journeys.pop(person).values(), key=lambda x: x[0]
                        )
                        if end - WINDOW <= ts <= end
                    ]
                cohort = purchase[person]
                status = "included" if cohort else "incomplete_history"
        elif d["stage"] in stages:
            status = "missing_contact"
        yield dict(
            cohort=cohort,
            cohort_status=status,
            path=path,
            deal=d["id"],
            stage=d["stage"],
            created_day=day,
            channel=event.get("channel") or d["channel"],
            current=current,
            credit=credit,
            reason=reason,
            linked=bool(event),
            paid=d["stage"] in stages,
            amount=d["amount"],
        )


def report(db, stages, start="0001-01-01", end="9999-12-31"):
    if datetime.fromisoformat(start) > datetime.fromisoformat(end):
        raise ValueError("FROM > TO")
    rows = [r for r in attribution(db, stages) if start <= r["created_day"] <= end]
    seen = defaultdict(list)
    for ident, stage in db.execute("select id,stage from history order by id,julianday(modified),rowid"):
        if not seen[ident] or seen[ident][-1]!=stage:
            seen[ident].append(stage)
    for row in rows:
        chain=seen[row["deal"]]
        if not chain or chain[-1]!=row["stage"]:
            chain.append(row["stage"])
        row["observed"] = chain
    # Visit events are browser visits, not contacts or all-time Metrika totals.
    counts = defaultdict(int)
    low = millis(start+"T00:00:00+03:00")
    high = millis(end+"T00:00:00+03:00")+86400000
    for (payload,) in db.execute(
        """select payload from events where json_extract(payload,'$.kind')='visit'
        and json_extract(payload,'$.at')>=? and json_extract(payload,'$.at')<?""",
        (low,high)
    ):
        counts[touch(json.loads(payload))]+=1
    included = {r["deal"] for r in rows}
    for r in rows:
        if r["cohort"] and r["cohort"] not in included:
            r["cohort"] = None
            r["cohort_status"] = "before_period"
    campaigns = defaultdict(lambda: dict(cost=None, revenue=0, orders=0))
    for c, v in db.execute(
        "select campaign,sum(amount) from cost where day between ? and ? group by campaign",
        (start, end),
    ):
        campaigns[c]["cost"] = v
    for r in rows:
        t = r["credit"]
        if r["paid"] and t[0] == "yandex" and paid(t) and t[2]:
            a = campaigns[t[2]]
            a["revenue"] += r["amount"]
            a["orders"] += 1
    for a in campaigns.values():
        a["drr_percent"] = (
            round(100 * a["cost"] / a["revenue"], 2)
            if a["revenue"] and a["cost"] is not None
            else None
        )
    return dict(
        period=[start, end],
        stage_names=dict(db.execute("select id,name from stage_labels")),
        paid_stages=list(stages),
        visit_groups=[dict(touch=k,count=v) for k,v in counts.items()],
        unlinked=sum(not r["linked"] for r in rows),
        currency="RUB / kopecks",
        total=len(rows),
        unknown=sum(r["credit"][0] == "unknown" for r in rows),
        paid=sum(r["paid"] for r in rows),
        direct=campaigns,
        deals=rows,
        metrika_visits=db.execute("select count(*) from metrika").fetchone()[0],
        last_sync=dict(
            db.execute("select source,max(finished_utc) from runs group by source")
        ),
    )


def demo(db):
    stamp = "2026-01-01T10:00:00+03:00"
    t = millis(stamp)
    base = dict(project="studio", visitor="demo", at=t)
    ingest(
        db,
        [
            dict(
                base,
                producer="browser",
                kind="visit",
                eventId="v",
                props=dict(utm_source="yandex", utm_medium="cpc", campaign_id="101"),
            ),
            dict(
                base,
                producer="backend",
                kind="deal_linked",
                eventId="d",
                requestId="abc",
                channel="catalog",
                dealId="1",
                at=t + 1000,
            ),
        ],
    )
    for i, contact in enumerate(["7", "7", "8"], 1):
        db.execute(
            "insert into deals values(?,?,?,?,?,?,?,?,?)",
            (
                str(i),
                stamp.replace("01-01", f"0{i}-01"),
                contact,
                "won" if i < 3 else "open",
                500000,
                "abc" if i == 1 else "",
                int(i == 2),
                "email",
                stamp,
            ),
        )
    db.execute("insert into cost values('2026-01-01','101',120000,20)")


if __name__ == "__main__":
    cmd = sys.argv[1]
    db = database(cmd == "demo")
    if cmd == "import":
        ingest(db, (json.loads(line) for line in sys.stdin if line.strip()))
    elif cmd in ("report", "demo"):
        if cmd == "demo":
            demo(db)
            stages = ["ready", "won"]
        else:
            stages = os.environ["PAID_STAGES"].split(",")
            if len(set(stages)) != 2 or "" in stages:
                raise ValueError("PAID_STAGES")
        period = [] if cmd == "demo" else [os.environ["FROM"], os.environ["TO"]]
        print(json.dumps(report(db, stages, *period), ensure_ascii=False, indent=2))
    else:
        raise SystemExit("demo | import | report")
