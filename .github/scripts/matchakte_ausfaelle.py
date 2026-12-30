#!/usr/bin/env python3
"""Erneuert apps/matchakte/ausfaelle.json aus den Verletzungs- und Sperrenseiten von soccernews.com.

Nur Python-Standardbibliothek. Aufruf aus dem Repo-Wurzelverzeichnis:
    python3 .github/scripts/matchakte_ausfaelle.py
Exit-Code 0 immer, wenn die Datei gültig ist; ausgegeben wird, welche Ligen erneuert wurden.
Ist eine Liga nicht abrufbar oder hat sie weniger als 8 Vereine, bleibt ihr alter Eintrag stehen.
"""
import datetime
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser

PATH = "apps/matchakte/ausfaelle.json"
BASE = "https://www.soccernews.com/soccer-stats/{}/injuries-suspensions/"
LEAGUES = {
    "bl": "bundesliga",
    "laliga": "la-liga",
    "seriea": "serie-a",
    "l1": "ligue-1",
}
MIN_CLUBS = 8
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def clean(s):
    return re.sub(r"\s+", " ", s or "").replace("|", "/").replace(";", ",").strip()


class TableParser(HTMLParser):
    """Liest die Zeilen aus table.sn-injury-table und table.sn-suspension-table."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.table = None  # "injury" | "suspension" | None
        self.rows = {"injury": [], "suspension": []}
        self.row = None
        self.cell = None
        self.span_stack = []  # Klassen offener Elemente innerhalb der Zelle

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "") or ""
        if tag == "table":
            if "sn-injury-table" in cls.split():
                self.table = "injury"
            elif "sn-suspension-table" in cls.split():
                self.table = "suspension"
            return
        if not self.table:
            return
        if tag == "tr" and "data-player" in a:
            self.row = {"club": a.get("data-club-name", ""), "cells": []}
        elif tag == "td" and self.row is not None:
            self.cell = {"text": "", "parts": {}}
            self.span_stack = []
        elif self.cell is not None and tag not in ("img", "br", "svg", "path"):
            self.span_stack.append(cls.split())

    def handle_endtag(self, tag):
        if tag == "table" and self.table:
            self.table = None
            return
        if not self.table:
            return
        if tag == "td" and self.cell is not None and self.row is not None:
            self.row["cells"].append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows[self.table].append(self.row)
            self.row = None
        elif self.cell is not None and self.span_stack and tag not in ("img", "br", "svg", "path"):
            self.span_stack.pop()

    def handle_data(self, data):
        if self.cell is None:
            return
        self.cell["text"] += data
        for classes in self.span_stack:
            for c in classes:
                if c.startswith("sn-"):
                    self.cell["parts"][c] = self.cell["parts"].get(c, "") + data


def part(cell, name):
    return clean(cell["parts"].get(name, ""))


def parse(html):
    p = TableParser()
    p.feed(html)
    clubs = {}  # Reihenfolge des ersten Auftretens bleibt erhalten
    for r in p.rows["injury"]:
        c = r["cells"]
        if len(c) < 5:
            continue
        name = part(c[0], "sn-player-name")
        reason = part(c[2], "sn-cell-main") or clean(c[2]["text"])
        ret = part(c[4], "sn-cell-main") or clean(c[4]["text"])
        if name:
            clubs.setdefault(clean(r["club"]), []).append(f"{name}|{reason}|{ret}")
    for r in p.rows["suspension"]:
        c = r["cells"]
        if len(c) < 5:
            continue
        name = part(c[0], "sn-player-name")
        reason = part(c[1], "sn-reason") or clean(c[1]["text"])
        ban = part(c[2], "sn-ban-primary")
        left = part(c[2], "sn-ban-secondary")
        eligible = part(c[4], "sn-cell-main") or clean(c[4]["text"])
        text = "Suspended: " + reason
        if ban:
            text += f", {ban}" + (f" ({left})" if left else "")
        if name:
            clubs.setdefault(clean(r["club"]), []).append(f"{name}|{text}|Eligible: {eligible}")
    lines = [f"{club}: " + "; ".join(players) for club, players in clubs.items() if club]
    stamps = re.findall(r"Last updated:\s*([^<]+?)\s*<", html)
    if len(stamps) >= 2 and stamps[0] != stamps[1]:
        page_updated = f"{stamps[0]} (injuries); suspensions: {stamps[1]}"
    elif stamps:
        page_updated = stamps[0]
    else:
        page_updated = ""
    return page_updated, lines


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def main():
    with open(PATH, encoding="utf-8") as f:
        old = json.load(f)
    leagues = {}
    report = []
    for key, slug in LEAGUES.items():
        try:
            page_updated, lines = parse(fetch(BASE.format(slug)))
            if len(lines) < MIN_CLUBS or not page_updated:
                raise ValueError(f"nur {len(lines)} Vereine / kein Datum")
            leagues[key] = {"pageUpdated": page_updated, "raw": "\n".join(lines)}
            report.append(f"{key}: neu ({page_updated}, {len(lines)} Vereine)")
        except Exception as e:  # Liga behält alten Stand
            leagues[key] = old["leagues"][key]
            report.append(f"{key}: alter Stand behalten ({e})")
    print("\n".join(report))
    if leagues == old.get("leagues"):
        print("Keine inhaltliche Änderung.")
        return
    new = {
        "version": 1,
        "updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "soccernews.com",
        "leagues": leagues,
    }
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, separators=(",", ":"))
    with open(PATH, encoding="utf-8") as f:
        json.load(f)
    print("Datei aktualisiert.")


if __name__ == "__main__":
    sys.exit(main())
