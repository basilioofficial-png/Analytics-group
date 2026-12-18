"""Preview or fill empty, dedicated Bitrix fields. Never create deals."""

import json, os, re, sys, time
from data import database, attribution
from sync import post


def plan(row, remote, fields):
    if row["reason"] == "conflict" or row["credit"][0] == "unknown":
        return {}
    values = [
        row["credit"][0],
        row["credit"][1],
        row["credit"][2],
        row["channel"],
        row["reason"],
    ]
    changes = {}
    for name, value in zip(fields, values, strict=True):
        if name not in remote:
            raise ValueError("Missing field " + name)
        if remote[name] and str(remote[name]) != value:
            return {}
        if value and not remote[name]:
            changes[name] = value
    return changes


def run(apply):
    env = os.environ
    fields = env["OUTPUT_FIELDS"].split(",")
    if (
        len(set(fields)) != 5
        or len(fields) != 5
        or not all(re.fullmatch("UF_CRM_[A-Z0-9_]+", f) for f in fields)
    ):
        raise ValueError("Expected five distinct field codes")
    if set(fields).intersection(
        [
            env["STUDIO_EVENT_FIELD"],
            "UF_CRM_ROISTAT",
            "UF_CRM_DEAL_URL_PAGE",
            "UF_CRM_DCT_YA_CID",
        ]
    ):
        raise ValueError("Reserved field")
    hook = env["B24_WRITE_HOOK" if apply else "B24_HOOK"].rstrip("/")
    if not hook.startswith("https://"):
        raise ValueError("HTTPS")

    def crm(method, body):
        time.sleep(0.6)
        result = json.loads(post(hook + "/crm.deal." + method + ".json", body)[1])
        if not result.get("result"):
            raise RuntimeError(result.get("error", "CRM error"))
        return result["result"]

    db = database()
    for row in attribution(db, []):
        if row["credit"][0] == "unknown":
            continue
        ident = row["deal"]
        remote = crm("get", {"id": ident})
        local = db.execute("select * from deals where id=?", (ident,)).fetchone()
        if (
            str(remote["CATEGORY_ID"]) != env["CATEGORY_ID"]
            or remote["DATE_MODIFY"] != local["modified"]
        ):
            print(ident, "stale")
            continue
        changes = plan(row, remote, fields)
        if changes:
            print(ident, json.dumps(changes, ensure_ascii=False), flush=True)
            if apply:
                crm("update", {"id": ident, "fields": changes})


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--apply"]):
        raise SystemExit("publish.py [--apply]")
    run("--apply" in sys.argv)
