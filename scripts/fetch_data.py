"""Recupere les donnees du dashboard et les ecrit dans data/*.json.

Lance par GitHub Actions (.github/workflows/donnees.yml). Chaque source est
independante : si l'une echoue, son ancien fichier est conserve.
"""
import datetime as dt
import email.utils
import html as htmlmod
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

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


# Meteo chez les enfants : (qui, commune, departement pour lever l'ambiguite)
FAMILLE = [("Natacha et Richard", "Saint-Calais", "Sarthe"),
           ("Sophie et Benoit", "Azay-le-Rideau", "Indre-et-Loire"),
           ("Mickael", "Bouffry", "Loir-et-Cher")]


def meteo_famille():
    out = []
    for who, town, dep in FAMILLE:
        g = json.loads(get("https://geocoding-api.open-meteo.com/v1/search?name=%s&count=10&language=fr&countryCode=FR"
                           % urllib.parse.quote(town)))
        res = g.get("results") or []
        res = [r for r in res if dep.lower() in (r.get("admin2") or "").lower()] or res
        if not res:
            print("commune introuvable :", town)
            continue
        r = res[0]
        print("%s -> %s (%s) %.3f,%.3f" % (town, r.get("name"), r.get("admin2"), r["latitude"], r["longitude"]))
        w = json.loads(get("https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f"
                           "&current=temperature_2m,weather_code&daily=temperature_2m_max,temperature_2m_min"
                           "&timezone=Europe%%2FParis&forecast_days=1" % (r["latitude"], r["longitude"])))
        out.append({"who": who, "town": r.get("name") or town, "temp": w["current"]["temperature_2m"],
                    "code": w["current"]["weather_code"], "min": w["daily"]["temperature_2m_min"][0],
                    "max": w["daily"]["temperature_2m_max"][0]})
    assert out
    save("meteo_famille.json", {"places": out})



def _clean_text(t):
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()



def resolve_google_news(link):
    """Les liens Google Actualites ne redirigent pas cote serveur : on demande
    a Google l'URL reelle de l'editeur (signature presente dans sa page)."""
    if "news.google.com" not in link:
        return link
    try:
        aid = link.split("/articles/")[1].split("?")[0]
        page = get(link, timeout=20).decode("utf-8", "replace")
        sig = re.search(r'data-n-a-sg="([^"]+)"', page).group(1)
        ts = int(re.search(r'data-n-a-ts="([^"]+)"', page).group(1))
        inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1,
                                            None, None, None, None, None, 0, 1],
                                           "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], aid, ts, sig])
        payload = urllib.parse.urlencode({"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])}).encode()
        req = urllib.request.Request("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=payload,
                                     headers={"User-Agent": "Mozilla/5.0",
                                              "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
        with urllib.request.urlopen(req, timeout=30) as r:
            resp = r.read().decode("utf-8", "replace")
        m = re.search(r'garturlres\\",\\"(https?://[^"\\]+)', resp)
        return m.group(1) if m else link
    except Exception as e:
        print("resolution Google Actualites KO", repr(e))
        return link

def article_text(link):
    """Texte lisible de l'article, extrait par le robot : la tablette (Chrome 95)
    affiche mal les sites de presse. Repli propre : resume seul si extraction pauvre."""
    try:
        req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"})
        with urllib.request.urlopen(req, timeout=20) as r:
            final = r.geturl()
            raw = r.read(3000000)
            charset = r.headers.get_content_charset() or "utf-8"
        page = raw.decode(charset, "replace")
    except Exception as e:
        print("article illisible", repr(e))
        return {}
    out = {"publisher": urllib.parse.urlparse(final).netloc.replace("www.", "")}
    m = re.search(r'<meta[^>]+(?:property|name)="(?:og:description|description)"[^>]+content="([^"]+)"', page, re.I) \
        or re.search(r'<meta[^>]+content="([^"]+)"[^>]+(?:property|name)="(?:og:description|description)"', page, re.I)
    if m:
        out["summary"] = _clean_text(m.group(1))[:600]
    paras = []
    # 1) Corps d'article structure (JSON-LD), le plus propre quand il existe.
    for block in re.findall(r'"articleBody"\s*:\s*"((?:[^"\\]|\\.)*)"', page):
        try:
            body = json.loads('"' + block + '"')
        except Exception:
            continue
        paras = [_clean_text(x) for x in re.split(r"\n+", body) if len(_clean_text(x)) > 60]
        if paras:
            break
    # 2) Sinon paragraphes <p> substantiels, hors navigation/pied de page.
    if not paras:
        page2 = re.sub(r"<(script|style|nav|footer|header|aside|form)[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
        seen = set()
        for chunk in re.findall(r"<p[^>]*>(.*?)</p>", page2, re.I | re.S):
            t = _clean_text(chunk)
            if len(t) > 80 and t not in seen and "cookie" not in t.lower():
                seen.add(t)
                paras.append(t)
    total, kept = 0, []
    for t in paras:
        if total > 6000:
            break
        kept.append(t)
        total += len(t)
    if total >= 400:
        out["text"] = kept
    return out

def news():
    # Actualites du XV de France (choix Benoit 12/12) : Google Actualites, sinon L'Equipe Rugby, sinon Rugbyrama.
    sources = ["https://news.google.com/rss/search?q=%22XV+de+France%22+rugby&hl=fr&gl=FR&ceid=FR:fr",
               "https://dwh.lequipe.fr/api/edito/rss?path=/Rugby/",
               "https://www.rugbyrama.fr/rss.xml"]
    last = None
    for url in sources:
        try:
            root = ET.fromstring(get(url))
            items = []
            for it in root.iter("item"):
                title = re.sub(r"\s+-\s+[^-]{2,40}$", "", (it.findtext("title") or "").strip()) \
                    if "google" in url else (it.findtext("title") or "").strip()
                link = (it.findtext("link") or "").strip()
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
                items.append({"title": title, "when": when, "link": link, "ts": ts,
                              "publisher": (it.findtext("source") or "").strip()})
            items.sort(key=lambda x: -x["ts"])
            items = [{"title": x["title"], "when": x["when"], "link": x["link"], "publisher": x.get("publisher", "")} for x in items[:4]]
            for x in items[:2]:  # seuls les 2 titres affiches sont cliquables
                x["link"] = resolve_google_news(x["link"])
                x.update(article_text(x["link"]))
            assert items, "aucun titre"
            src = "Google Actualités" if "google" in url else ("L'Équipe" if "lequipe" in url else "Rugbyrama")
            save("news.json", {"updated": dt.datetime.utcnow().isoformat() + "Z",
                               "source": src, "items": items})
            return
        except Exception as e:
            print("source presse KO", url, repr(e))
            last = e
    raise last


# Matchs du XV de France connus a l'avance (calendrier officiel du Tournoi 2027, heures de Paris).
# Les resultats et les autres matchs sont completes automatiquement depuis ESPN.
FIXTURES = [
    ("2027-02-06T17:40", "France", "Pays de Galles", "Stade de France", "Tournoi des 6 Nations"),
    ("2027-02-14T16:10", "Angleterre", "France", "Twickenham, Londres", "Tournoi des 6 Nations"),
    ("2027-02-21T16:10", "France", "Écosse", "Stade de France", "Tournoi des 6 Nations"),
    ("2027-03-06T15:10", "Italie", "France", "Stade olympique, Rome", "Tournoi des 6 Nations"),
    ("2027-03-13T21:10", "Irlande", "France", "Aviva Stadium, Dublin", "Tournoi des 6 Nations"),
]
FR_TEAMS = {"England": "Angleterre", "Wales": "Pays de Galles", "Scotland": "Écosse", "Ireland": "Irlande",
            "Italy": "Italie", "New Zealand": "Nouvelle-Zélande", "South Africa": "Afrique du Sud",
            "Australia": "Australie", "Argentina": "Argentine", "Japan": "Japon", "Fiji": "Fidji",
            "Georgia": "Géorgie", "United States": "États-Unis", "USA": "États-Unis", "Chile": "Chili",
            "Romania": "Roumanie", "Spain": "Espagne", "Canada": "Canada", "Samoa": "Samoa", "Tonga": "Tonga",
            "Uruguay": "Uruguay", "Portugal": "Portugal", "France": "France", "Namibia": "Namibie"}
ESPN_LEAGUES = {"180659": "Tournoi des 6 Nations", "17567": "Nations Championship", "289234": "Match international", "164205": "Coupe du monde"}


def rugby():
    paris = dt.timezone(dt.timedelta(hours=1))
    now = dt.datetime.now(paris)
    matches = {}
    for when, home, away, venue, comp in FIXTURES:
        matches[when[:10]] = {"key": when[:10], "kickoff": when, "home": home, "away": away, "venue": venue,
                              "comp": comp, "done": False}
    year = now.year
    for lg, comp in ESPN_LEAGUES.items():
        for q in ("", "?dates=%d" % (year - 1), "?dates=%d" % year, "?dates=%d" % (year + 1)):
            try:
                j = json.loads(get("https://site.api.espn.com/apis/site/v2/sports/rugby/%s/scoreboard%s" % (lg, q)))
            except Exception as e:
                print("espn KO", lg, q, repr(e))
                continue
            for ev in j.get("events", []):
                c = ev["competitions"][0]
                teams = {x.get("homeAway"): x for x in c.get("competitors", [])}
                names = [x["team"]["displayName"] for x in c.get("competitors", [])]
                if "France" not in names or len(teams) < 2:
                    continue
                k = dt.datetime.strptime(ev["date"][:16], "%Y-%m-%dT%H:%M").replace(tzinfo=dt.timezone.utc).astimezone(paris)
                h, a = teams["home"], teams["away"]
                st = c.get("status", ev.get("status", {})).get("type", {})
                m = matches.get(k.strftime("%Y-%m-%d"), {})
                m.update({"key": k.strftime("%Y-%m-%d"), "kickoff": k.strftime("%Y-%m-%dT%H:%M"),
                          "home": FR_TEAMS.get(h["team"]["displayName"], h["team"]["displayName"]),
                          "away": FR_TEAMS.get(a["team"]["displayName"], a["team"]["displayName"]),
                          "venue": m.get("venue") or (c.get("venue") or {}).get("fullName", ""),
                          "comp": m.get("comp") or comp, "done": bool(st.get("completed"))})
                if st.get("completed"):
                    m["hs"], m["as"] = int(h.get("score") or 0), int(a.get("score") or 0)
                matches[m["key"]] = m
    allm = sorted(matches.values(), key=lambda x: x["kickoff"])
    nowk = now.strftime("%Y-%m-%dT%H:%M")
    results = [m for m in allm if m.get("done")][-4:]
    upcoming = [m for m in allm if not m.get("done") and m["kickoff"] >= (now - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")][:3]
    save("rugby.json", {"updated": nowk, "next": upcoming, "results": results[::-1], "all": allm[-30:]})


def main():
    os.makedirs(DATA, exist_ok=True)
    failed = []
    for fn in (meteo, meteo_famille, news, rugby):
        try:
            fn()
        except Exception as e:  # une source en panne ne bloque pas les autres
            print("ECHEC", fn.__name__, repr(e), file=sys.stderr)
            failed.append(fn.__name__)
    if "meteo" in failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
