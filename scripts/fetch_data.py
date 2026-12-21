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


BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.5",
    "Accept-Encoding": "gzip, deflate",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none",
}

def _fetch(url, headers=None, timeout=20):
    import gzip as gz
    req = urllib.request.Request(url, headers=headers or BROWSER_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(4000000)
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gz.decompress(raw)
        charset = r.headers.get_content_charset() or "utf-8"
        return r.geturl(), raw.decode(charset, "replace")

def _parse_article(page):
    out = {}
    for pat in (r'<meta[^>]+(?:property|name)="(?:og:description|twitter:description|description)"[^>]+content="([^"]+)"',
                r'<meta[^>]+content="([^"]+)"[^>]+(?:property|name)="(?:og:description|twitter:description|description)"',
                r'"description"\s*:\s*"((?:[^"\\]|\\.){60,600})"'):
        m = re.search(pat, page, re.I)
        if m:
            try:
                txt = json.loads('"' + m.group(1) + '"') if "\\" in m.group(1) else m.group(1)
            except Exception:
                txt = m.group(1)
            txt = _clean_text(txt)
            if len(txt) > 40 and "security service" not in txt.lower() and "not a bot" not in txt.lower():
                out["summary"] = txt[:700]
                break
    paras = []
    for block in re.findall(r'"articleBody"\s*:\s*"((?:[^"\\]|\\.)*)"', page):
        try:
            body = json.loads('"' + block + '"')
        except Exception:
            continue
        chunks = re.split(r"\n+", body) if "\n" in body else re.split(r"(?<=[.!?])\s+", _clean_text(body))
        paras, buf = [], ""
        for c in chunks:
            buf = (buf + " " + _clean_text(c)).strip()
            if len(buf) > 220:
                paras.append(buf); buf = ""
        if len(buf) > 60:
            paras.append(buf)
        if paras:
            break
    if not paras:
        page2 = re.sub(r"<(script|style|nav|footer|header|aside|form|noscript)[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
        seen = set()
        for chunk in re.findall(r"<(?:p|h2)[^>]*>(.*?)</(?:p|h2)>", page2, re.I | re.S):
            t = _clean_text(chunk)
            low = t.lower()
            if len(t) > 70 and t not in seen and not any(k in low for k in ("cookie", "abonnez", "newsletter", "publicité", "tous droits")):
                seen.add(t)
                paras.append(t)
    total, kept = 0, []
    for t in paras:
        if total > 6000:
            break
        kept.append(t)
        total += len(t)
    if total >= 180:
        out["text"] = kept
    return out

def _jina_text(link):
    """Lecteur tiers gratuit sans cle : rend l'article en markdown propre."""
    try:
        _, md = _fetch("https://r.jina.ai/" + link, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/plain"}, timeout=30)
    except Exception as e:
        print("jina KO", repr(e))
        return {}
    paras = []
    for line in md.splitlines():
        t = line.strip()
        if not t or t.startswith(("#", "Title:", "URL Source:", "Markdown Content:", "Published Time:", "Warning:")):
            continue
        t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
        t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
        t = _clean_text(t.lstrip(">* -"))
        if len(t) > 70 and not any(k in t.lower() for k in ("cookie", "permission to access", "access denied", "403 forbidden", "enable javascript")):
            paras.append(t)
    if sum(len(p) for p in paras) >= 250:
        return {"text": paras[:30], "summary": paras[0][:700]}
    if paras:
        return {"summary": paras[0][:700]}
    return {}

_RSS_CACHE = []
def _rss_summary(title):
    """Repli : retrouver l'article (ou un sujet identique) dans les flux rugby,
    dont la description contient le chapo, quand l'editeur bloque le robot."""
    global _RSS_CACHE
    if not _RSS_CACHE:
        for url in ("https://dwh.lequipe.fr/api/edito/rss?path=/Rugby/",
                    "https://www.rugbyrama.fr/rss.xml",
                    "https://rmcsport.bfmtv.com/rss/rugby/",
                    "https://www.franceinfo.fr/sports.rss"):
            try:
                root = ET.fromstring(_fetch(url, timeout=15)[1].encode("utf-8", "replace"))
                for it in root.iter("item"):
                    desc = ""
                    for tag in ("description", "{http://purl.org/rss/1.0/modules/content/}encoded"):
                        if it.findtext(tag):
                            desc = _clean_text(it.findtext(tag))
                            break
                    _RSS_CACHE.append(((it.findtext("title") or ""), desc))
            except Exception as e:
                print("rss repli KO", url, repr(e))
    words = set(re.findall(r"[a-zà-ÿ]{4,}", title.lower()))
    best, score = "", 0
    for t, desc in _RSS_CACHE:
        s = len(words & set(re.findall(r"[a-zà-ÿ]{4,}", t.lower())))
        if s > score and len(desc) > 80:
            best, score = desc, s
    if score >= 3:
        paras = [p for p in re.split(r"(?<=[.!?])\s+", best) if len(p) > 40]
        return {"summary": best[:700], "text": paras} if len(best) >= 250 else {"summary": best[:700]}
    return {}

def article_text(link, title=""):
    """Texte lisible de l'article, extrait par le robot : la tablette (Chrome 95)
    affiche mal les sites de presse. Plusieurs voies, dans l'ordre : page directe
    (en-tetes navigateur), variantes AMP, lecteur tiers, chapo des flux RSS."""
    host = urllib.parse.urlparse(link).netloc
    amp_host = host.replace(".", "-") + ".cdn.ampproject.org"
    candidates = [link,
                  link + ("&" if "?" in link else "?") + "output=1",
                  "https://%s/c/s/%s" % (amp_host, link.split("://", 1)[1])]
    for url in candidates:
        try:
            final, page = _fetch(url)
            out = _parse_article(page)
            print("article", url[:70], "->", sorted(out), len(page))
            if out.get("text"):
                return out
            if out.get("summary"):
                fallback = out
            else:
                fallback = {}
        except Exception as e:
            print("article illisible", url[:70], repr(e))
            fallback = {}
    out = _jina_text(link)
    if out.get("text"):
        return out
    if out.get("summary") and not fallback.get("summary"):
        fallback = out
    if not fallback.get("text") and title:
        rss = _rss_summary(title)
        if rss.get("text") or (rss.get("summary") and not fallback.get("summary")):
            return rss
    return fallback

def _rss_items(url):
    root = ET.fromstring(_fetch(url, timeout=20)[1].encode("utf-8", "replace"))
    out = []
    for it in root.iter("item"):
        title = _clean_text(it.findtext("title") or "")
        link = (it.findtext("link") or "").strip()
        desc = ""
        for tag in ("{http://purl.org/rss/1.0/modules/content/}encoded", "description"):
            if it.findtext(tag):
                desc = _clean_text(it.findtext(tag))
                if len(desc) > 60:
                    break
        when, ts = "", 0
        pub = it.findtext("pubDate")
        if pub:
            try:
                d = email.utils.parsedate_to_datetime(pub).astimezone(dt.timezone(dt.timedelta(hours=1)))
                when, ts = "%s à %dh%02d" % (fr_date(d), d.hour, d.minute), d.timestamp()
            except Exception:
                pass
        if title and link:
            out.append({"title": title, "when": when, "link": link, "ts": ts, "desc": desc})
    return out

def news():
    # Actualites XV de France : les editeurs bloquent le robot (anti-bot), donc
    # source principale = flux RSS rugby dont la description contient le chapo,
    # lisible tel quel sur la tablette. Extraction directe en bonus seulement.
    feeds = [("Rugbyrama", "https://www.rugbyrama.fr/rss.xml"),
             ("Midi Olympique", "https://www.midi-olympique.fr/rss.xml"),
             ("L'Équipe", "https://dwh.lequipe.fr/api/edito/rss?path=/Rugby/"),
             ("RMC Sport", "https://rmcsport.bfmtv.com/rss/rugby/"),
             ("franceinfo", "https://www.franceinfo.fr/sports.rss")]
    cands = []
    for name, url in feeds:
        try:
            got = _rss_items(url)
            print("flux", name, len(got), "titres, chapos", sum(1 for x in got if len(x["desc"]) > 80))
            for x in got:
                x["publisher"] = name
            cands += got
        except Exception as e:
            print("flux KO", name, repr(e))
    keys = ("xv de france", "bleus", "galthié", "dupont", "équipe de france")
    picked = [x for x in cands if any(k in (x["title"] + " " + x["desc"]).lower() for k in keys)]
    picked.sort(key=lambda x: -x["ts"])
    seen, items = set(), []
    for x in picked:
        k = x["title"].lower()[:60]
        if k in seen:
            continue
        seen.add(k)
        item = {"title": x["title"], "when": x["when"], "link": x["link"], "publisher": x["publisher"]}
        if len(x["desc"]) > 60:
            item["summary"] = x["desc"][:900]
            paras = [p for p in re.split(r"(?<=[.!?])\s+", x["desc"]) if len(p) > 40]
            if len(x["desc"]) >= 250:
                item["text"] = paras
        items.append(item)
        if len(items) >= 4:
            break
    if len(items) >= 2:
        for x in items[:2]:
            extra = article_text(x["link"], x["title"])
            if extra.get("text"):
                x["text"] = extra["text"]
            if extra.get("summary") and not x.get("summary"):
                x["summary"] = extra["summary"]
        save("news.json", {"updated": dt.datetime.utcnow().isoformat() + "Z",
                           "source": "Flux rugby", "items": items})
        return
    # Repli historique : Google Actualites
    root = ET.fromstring(get("https://news.google.com/rss/search?q=%22XV+de+France%22+rugby&hl=fr&gl=FR&ceid=FR:fr"))
    items = []
    for it in root.iter("item"):
        title = re.sub(r"\s+-\s+[^-]{2,40}$", "", (it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip()
        if not title:
            continue
        when, ts = "", 0
        pub = it.findtext("pubDate")
        if pub:
            try:
                d = email.utils.parsedate_to_datetime(pub).astimezone(dt.timezone(dt.timedelta(hours=1)))
                when, ts = "%s à %dh%02d" % (fr_date(d), d.hour, d.minute), d.timestamp()
            except Exception:
                pass
        items.append({"title": title, "when": when, "link": link, "ts": ts,
                      "publisher": (it.findtext("source") or "").strip()})
    items.sort(key=lambda x: -x["ts"])
    items = [{"title": x["title"], "when": x["when"], "link": x["link"], "publisher": x["publisher"]} for x in items[:4]]
    for x in items[:2]:
        x["link"] = resolve_google_news(x["link"])
        extra = article_text(x["link"], x["title"])
        if extra.get("text"):
            x["text"] = extra["text"]
        if extra.get("summary"):
            x["summary"] = extra["summary"]
    assert items, "aucun titre"
    save("news.json", {"updated": dt.datetime.utcnow().isoformat() + "Z",
                       "source": "Google Actualités", "items": items})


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
    # Ne jamais faire echouer le job : sinon l'etape Enregistrer est sautee
    # et meme les sources reussies (presse) ne sont pas publiees.
    if failed:
        print("sources en echec :", ", ".join(failed), file=sys.stderr)


if __name__ == "__main__":
    main()
