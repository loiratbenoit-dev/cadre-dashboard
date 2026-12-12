"""Recupere les donnees du dashboard et les ecrit dans data/*.json.

Lance par GitHub Actions (.github/workflows/donnees.yml). Chaque source est
independante : si l'une echoue, son ancien fichier est conserve.
"""
import csv
import datetime as dt
import email.utils
import io
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
UA = {"User-Agent": "Mozilla/5.0 (dashboard familial)"}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def save(name, obj):
    path = os.path.join(DATA, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print("ok", name)


def fr_date(d):
    return "%s %d %s" % (JOURS[d.weekday()], d.day, MOIS[d.month - 1])


def meteo():
    url = ("https://api.open-meteo.com/v1/forecast?latitude=47.887&longitude=0.806"
           "&current=temperature_2m,precipitation,wind_speed_10m,weather_code"
           "&hourly=precipitation_probability,precipitation,wind_speed_10m,wind_gusts_10m"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
           "precipitation_probability_max,sunrise,sunset,wind_speed_10m_max"
           "&timezone=Europe%2FParis&forecast_days=4")
    j = json.loads(get(url))
    assert "current" in j and "daily" in j
    save("meteo.json", j)


def news():
    url = ("https://news.google.com/rss/search?q=site:lanouvellerepublique.fr+loir-et-cher"
           "+when:2d&hl=fr&gl=FR&ceid=FR:fr")
    root = ET.fromstring(get(url))
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        title = re.sub(r"\s+-\s+(La Nouvelle République.*|lanouvellerepublique\.fr)\s*$", "", title, flags=re.I)
        if not title:
            continue
        when, ts = "", 0
        pub = it.findtext("pubDate")
        if pub:
            try:
                d = email.utils.parsedate_to_datetime(pub).astimezone(
                    dt.timezone(dt.timedelta(hours=1)))
                when = "%s à %dh%02d" % (fr_date(d), d.hour, d.minute)
                ts = d.timestamp()
            except Exception:
                pass
        items.append({"title": title, "when": when, "ts": ts})
    items.sort(key=lambda x: -x["ts"])
    items = [{"title": x["title"], "when": x["when"]} for x in items[:3]]
    assert items, "aucun titre"
    save("news.json", {"updated": dt.datetime.utcnow().isoformat() + "Z", "items": items})


def loto_rows(url):
    z = zipfile.ZipFile(io.BytesIO(get(url)))
    for name in z.namelist():
        if name.lower().endswith(".csv"):
            text = z.read(name).decode("latin-1")
            for r in csv.DictReader(io.StringIO(text), delimiter=";"):
                yield r


def parse_day(raw):
    raw = (raw or "").strip()
    for fmt in ("%d/%m/%Y", "%Y%m%d", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def loto_api():
    # Point d'acces utilise par le site fdj.fr (non documente, peut changer).
    j = json.loads(get("https://www.fdj.fr/api/service-draws/v1/games/loto/draws?include=results&range=0-0"))
    print("api loto:", json.dumps(j, ensure_ascii=False)[:600])
    return j


def loto():
    try:
        loto_api()
    except Exception as e:
        print("api loto KO", repr(e))
    # Les liens de telechargement changent : on les lit sur la page historique de la FDJ.
    page = get("https://www.fdj.fr/jeux-de-tirage/loto/historique").decode("utf-8", "replace")
    urls = sorted(set(re.findall(r"https://[^\"'\s]*static-draws[^\"'\s]*?\.zip", page)))
    urls = [u for u in urls if "loto" in u.lower() and "grand" not in u.lower() and "super" not in u.lower()]
    print("liens loto:", urls)
    best = None
    for u in urls:
        try:
            for r in loto_rows(u):
                d = parse_day(r.get("date_de_tirage"))
                if d and "boule_1" in r and (best is None or d > best[0]):
                    best = (d, r)
        except Exception as e:
            print("lien ignore", u, repr(e))
    assert best, "aucun tirage"
    d, r = best
    age = (dt.date.today() - d).days
    assert age <= 10, "dernier tirage trop ancien : %s" % d
    nums = sorted(int(r["boule_%d" % i]) for i in range(1, 6))
    nxt = d + dt.timedelta(days=1)
    while nxt.weekday() not in (0, 2, 5):  # lundi, mercredi, samedi
        nxt += dt.timedelta(days=1)
    save("loto.json", {"date": "Tirage du " + fr_date(d), "numbers": nums,
                       "chance": int(r["numero_chance"]), "next": fr_date(nxt)})


def main():
    os.makedirs(DATA, exist_ok=True)
    failed = []
    for fn in (meteo, news, loto):
        try:
            fn()
        except Exception as e:  # une source en panne ne bloque pas les autres
            print("ECHEC", fn.__name__, repr(e), file=sys.stderr)
            failed.append(fn.__name__)
    if "meteo" in failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
