"""Loopback Bitrix receiver behind a TLS reverse proxy, plus a separate queue consumer."""

import hmac
import os
import sqlite3
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from data import database
from sync import bitrix


def queue():
    os.umask(0o077)
    Path("private").mkdir(exist_ok=True)
    conn = sqlite3.connect("private/notifications.sqlite", timeout=2)
    conn.execute(
        "create table if not exists pending(id text primary key, revision integer)"
    )
    return conn


def accept(conn, raw, secret):
    fields = parse_qs(raw.decode("ascii"), max_num_fields=100)
    token = fields.get("auth[application_token]", [""])[0]
    if not secret or not hmac.compare_digest(token.encode(), secret.encode()):
        return 403
    if fields.get("event") not in (["ONCRMDEALADD"], ["ONCRMDEALUPDATE"]):
        return 400
    ident = fields.get("data[FIELDS][ID]", [""])[0]
    if not ident.isascii() or not ident.isdigit() or len(ident) > 20:
        return 400
    with conn:
        conn.execute(
            "insert or replace into pending values(?,?)", (ident, time.time_ns())
        )
    return 200


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if (
            self.path != "/bitrix/events"
            or self.headers.get_content_type() != "application/x-www-form-urlencoded"
        ):
            self.send_error(400)
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 16384:
                self.send_error(413)
                return
            self.connection.settimeout(3)
            code = accept(
                self.server.conn, self.rfile.read(n), os.environ["B24_EVENT_TOKEN"]
            )
        except ValueError:
            code = 400
        except (sqlite3.Error, OSError):
            code = 503
        self.send_response(code)
        self.end_headers()


def consume(conn, db):
    for ident, rev in conn.execute(
        "select id,revision from pending order by revision limit 100"
    ).fetchall():
        rows = list(bitrix(ident=ident))
        if any(row[0] != ident for row in rows):
            raise ValueError("CRM ID mismatch")
        with db:
            db.executemany(
                "insert or replace into deals values(?,?,?,?,?,?,?,?,?)", rows
            )
            db.executemany(
                "insert or ignore into history values(?,?,?,?,?,?,?,?,?)", rows
            )
        with conn:
            conn.execute("delete from pending where id=? and revision=?", (ident, rev))
        time.sleep(0.6)


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"] and os.environ.get("B24_EVENT_TOKEN"):
        with HTTPServer(("127.0.0.1", 8765), Handler) as server:
            server.conn = queue()
            server.serve_forever()
    elif sys.argv[1:] == ["consume"]:
        consume(queue(), database())
    else:
        raise SystemExit("serve (requires B24_EVENT_TOKEN) | consume")
