from sync import post, env, json, time


def read(method, params, key=None):
    url = env["B24_HOOK"].rstrip("/")
    if not url.startswith("https://"):
        raise ValueError("HTTPS")
    out = []
    while True:
        reply = json.loads(post(url + "/" + method + ".json", params)[1])
        if "error" in reply:
            raise ValueError(reply["error"])
        out.extend(reply["result"][key] if key else reply["result"])
        if "next" not in reply:
            return out
        params["start"] = reply["next"]
        time.sleep(0.6)


def resolve(rows):
    result = []
    for name in ["Готов к выдаче", "Сделка успешна"]:
        ids = [
            r["STATUS_ID"]
            for r in rows
            if r["NAME"].strip().casefold() == name.casefold()
        ]
        if len(ids) != 1:
            raise ValueError("Проверьте название и ID вручную: " + name)
        result += ids
    return result


if __name__ == "__main__":
    cats = read("crm.category.list", {"entityTypeId": 2}, "categories")
    print([(x["id"], x["name"]) for x in cats])
    cid = env.get("CATEGORY_ID")
    if not cid:
        raise SystemExit("Выберите CATEGORY_ID и запустите ещё раз")
    if cid not in [str(x["id"]) for x in cats]:
        raise ValueError("CATEGORY_ID")
    stages = read(
        "crm.status.list",
        {"filter": {"ENTITY_ID": "DEAL_STAGE" if cid == "0" else "DEAL_STAGE_" + cid}},
    )
    print([(r["STATUS_ID"], r["NAME"]) for r in stages])
    from data import database
    with database() as db:
        db.execute("delete from stage_labels")
        db.executemany("insert into stage_labels values(?,?)",
                       [(s["STATUS_ID"],s["NAME"]) for s in stages])
    print("PAID_STAGES=" + ",".join(resolve(stages)))
