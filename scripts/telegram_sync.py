"""Recupere les messages du groupe Telegram familial et les publie CHIFFRES.

Lance par .github/workflows/telegram.yml. Secrets requis :
  TELEGRAM_TOKEN : token du robot (BotFather)
  DASHBOARD_KEY  : code de la famille, saisi une fois sur la tablette

Tout ce qui est publie (index et fichiers) est chiffre en AES-256-GCM avec
la cle SHA-256(code). Seul le fichier d'etat (numero du dernier message lu)
est en clair : il ne contient rien de personnel.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TG = os.path.join(ROOT, "data", "tg")
STATE = os.path.join(ROOT, "data", "tg_state.json")
PARIS = ZoneInfo("Europe/Paris")
MAX_PHOTOS = 600
MAX_BYTES = 20 * 1024 * 1024  # limite de telechargement de l'API Bot


def aes_key(code):
    norm = re.sub(r"[^A-Z0-9]", "", code.upper())
    return hashlib.sha256(norm.encode()).digest()


def enc(key, data):
    iv = os.urandom(12)
    return iv + AESGCM(key).encrypt(iv, data, None)


def dec(key, blob):
    return AESGCM(key).decrypt(blob[:12], blob[12:], None)


def fetch(url, timeout):
    # Le reseau des serveurs GitHub coupe parfois la connexion : on reessaie.
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read()
        except OSError as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise last


def api(token, method, **params):
    url = "https://api.telegram.org/bot%s/%s?%s" % (token, method, urllib.parse.urlencode(params))
    j = json.loads(fetch(url, 40))
    if not j.get("ok"):
        raise RuntimeError("Telegram %s: %s" % (method, j.get("description")))
    return j["result"]


def download(token, file_id):
    info = api(token, "getFile", file_id=file_id)
    if info.get("file_size", 0) > MAX_BYTES:
        return None
    url = "https://api.telegram.org/file/bot%s/%s" % (token, info["file_path"])
    return fetch(url, 120)


def to_mp3(data):
    import subprocess
    import tempfile
    import shutil
    try:
        if not shutil.which("ffmpeg"):  # installe seulement quand un vocal arrive
            subprocess.run("sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends ffmpeg",
                           shell=True, check=True, timeout=300)
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "in"), os.path.join(d, "out.mp3")
            with open(src, "wb") as f:
                f.write(data)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-ac", "1",
                            "-b:a", "64k", dst], check=True, timeout=120)
            with open(dst, "rb") as f:
                return f.read()
    except Exception as e:
        print("conversion MP3 impossible", repr(e))
        return None


def say(token, chat_id, text):
    try:
        api(token, "sendMessage", chat_id=chat_id, text=text)
    except Exception as e:
        print("Reponse au prive impossible : %s" % e)


def is_member(token, state, uid):
    """Vrai si uid est membre du groupe familial (verifie une fois, puis memorise)."""
    if not uid or state.get("chat_id") is None:
        return False
    ok = state.setdefault("members_ok", [])
    if uid in ok:
        return True
    try:
        st = api(token, "getChatMember", chat_id=state["chat_id"], user_id=uid).get("status")
    except Exception as e:
        print("Verification membre impossible : %s" % e)
        return False
    if st in ("creator", "administrator", "member", "restricted"):
        ok.append(uid)
        return True
    return False


def next_match(when):
    """Prochain match du XV de France pas encore commence (data/rugby.json ecrit par fetch_data.py)."""
    try:
        with open(os.path.join(ROOT, "data", "rugby.json"), encoding="utf-8") as f:
            r = json.load(f)
    except Exception:
        return None
    k = when.strftime("%Y-%m-%dT%H:%M")
    for mt in r.get("all", []):
        if not mt.get("done") and mt["kickoff"] > k:
            return mt
    return None


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    code = os.environ.get("DASHBOARD_KEY", "").strip()
    if not token or not code:
        print("Secrets TELEGRAM_TOKEN / DASHBOARD_KEY absents : rien a faire.")
        return
    key = aes_key(code)
    os.makedirs(TG, exist_ok=True)
    state = load_json(STATE, {"offset": 0, "chat_id": None})
    index_path = os.path.join(TG, "index.bin")
    index = {"messages": [], "birthdays": [], "photos": []}
    if os.path.exists(index_path):
        try:
            index = json.loads(dec(key, open(index_path, "rb").read()))
        except Exception:
            print("Index illisible (code change ?) : on repart de zero.")

    me = api(token, "getMe")
    hook = api(token, "getWebhookInfo")
    print("robot @%s, lit tous les messages du groupe : %s, webhook : %s, en attente : %s" % (
        me.get("username"), me.get("can_read_all_group_messages"), bool(hook.get("url")),
        hook.get("pending_update_count")))
    updates = api(token, "getUpdates", offset=state["offset"], timeout=0,
                  allowed_updates=json.dumps(["message"]))
    changed = False
    for u in updates:
        state["offset"] = u["update_id"] + 1
        m = u.get("message")
        if not m:
            continue
        cid = m["chat"]["id"]
        private = m["chat"]["type"] == "private"
        if private:
            # Message prive au robot : accepte seulement d'un membre du groupe familial.
            uid = (m.get("from") or {}).get("id")
            if not is_member(token, state, uid):
                say(token, cid, "Désolé, seuls les membres du groupe familial peuvent écrire au cadre.")
                continue
        elif m["chat"]["type"] not in ("group", "supergroup"):
            continue
        elif state.get("chat_id") is None:
            state["chat_id"] = cid  # le premier groupe vu devient le seul accepte
        if not private and cid != state["chat_id"]:
            if m.get("migrate_from_chat_id") == state["chat_id"]:
                state["chat_id"] = cid  # groupe passe en supergroupe
            else:
                print("Message d'un autre groupe ignore.")
                continue
        when = dt.datetime.fromtimestamp(m["date"], PARIS)
        who = (m.get("from") or {}).get("first_name") or "Quelqu'un"
        text = (m.get("text") or m.get("caption") or "").strip()
        mid = ("p%d" % m["message_id"]) if private else m["message_id"]
        item = {"id": mid, "date": when.strftime("%Y-%m-%d"),
                "time": "%dh%02d" % (when.hour, when.minute), "from": who, "text": text}

        md = re.match(r"^/anniv\w*(?:@\w+)?\s+(.+?)\s+(?:suppr\w*|effacer|retirer)\s*$", text, re.I)
        if md:
            name = md.group(1)
            index["birthdays"] = [b for b in index["birthdays"] if b["name"].lower() != name.lower()]
            changed = True
            if private:
                say(token, cid, "Anniversaire retiré : %s." % name)
            continue
        ma = re.match(r"^/anniv\w*(?:@\w+)?\s+(.+?)\s+(\d{1,2})[/.-](\d{1,2})\s*$", text, re.I)
        if ma:
            name, d, mo = ma.group(1), int(ma.group(2)), int(ma.group(3))
            index["birthdays"] = [b for b in index["birthdays"] if b["name"].lower() != name.lower()]
            index["birthdays"].append({"name": name, "day": d, "month": mo})
            changed = True
            if private:
                say(token, cid, "Anniversaire noté : %s le %02d/%02d." % (name, d, mo))
            continue
        mp = re.match(r"^/prono\w*(?:@\w+)?\s+(\d{1,3})\s*[-/a:]\s*(\d{1,3})\s*$", text, re.I)
        if mp:
            # Pronostic pour le prochain match du XV de France : score de la France d'abord.
            nxt = next_match(when)
            if not nxt:
                if private:
                    say(token, cid, "Pas de match du XV de France programmé pour l'instant.")
                continue
            uid = str((m.get("from") or {}).get("id"))
            pr = index.setdefault("pronos", {}).setdefault(nxt["key"], {})
            pr[uid] = {"name": who, "fr": int(mp.group(1)), "adv": int(mp.group(2))}
            changed = True
            adv = nxt["away"] if nxt["home"] == "France" else nxt["home"]
            say(token, cid, "Pronostic noté pour France - %s : %s à %s." % (adv, mp.group(1), mp.group(2)))
            continue
        if re.match(r"^/suppr", text, re.I):
            rep = (m.get("reply_to_message") or {}).get("message_id")
            if rep and private:
                rep = "p%d" % rep
            if rep:
                index["photos"] = [p for p in index["photos"] if p.get("id") != rep]
                index["messages"] = [x for x in index["messages"] if x.get("id") != rep]
                changed = True
                if private:
                    say(token, cid, "Supprimé du cadre.")
            continue
        mr = re.match(r"^/retirer\w*(?:@\w+)?\s+(.+)$", text, re.I)
        if mr:
            # Tri depuis la tablette : retire ces photos du diaporama (pas des messages).
            wanted = set(re.split(r"[\s,]+", mr.group(1).strip()))
            before = len(index["photos"])
            index["photos"] = [p for p in index["photos"]
                               if p.get("file", "").replace("data/tg/", "").replace(".bin", "") not in wanted
                               and str(p.get("id")) not in wanted]
            removed = before - len(index["photos"])
            if removed:
                changed = True
            if private:
                say(token, cid, "%d photo(s) retiree(s) du diaporama." % removed)
            continue
        if text.startswith("/"):
            continue

        # "#cadre" dans la legende : la photo va seulement au diaporama, pas dans les messages.
        # Pour un album, seule la 1re photo porte la legende : on retient son media_group_id.
        groups = state.setdefault("frame_groups", [])
        mg = m.get("media_group_id")
        only_frame = bool(re.search(r"#cadre\b", text, re.I))
        if only_frame and mg and mg not in groups:
            groups.append(mg)
            del groups[:-20]
        if mg and mg in groups:
            only_frame = True
        text = re.sub(r"\s*#cadre\b", "", text, flags=re.I).strip()
        item["text"] = text

        media = None
        if m.get("photo"):
            # Taille <= 1280 px : la tablette (Android 5, peu de memoire) ferme Chrome sinon.
            sizes = [p for p in m["photo"] if max(p.get("width", 0), p.get("height", 0)) <= 1280]
            media = ("photo", (sizes or m["photo"][:1])[-1], "image/jpeg")
        elif m.get("voice"):
            media = ("audio", m["voice"], m["voice"].get("mime_type", "audio/ogg"))
        elif m.get("audio"):
            media = ("audio", m["audio"], m["audio"].get("mime_type", "audio/mpeg"))
        elif m.get("video"):
            media = ("video", m["video"], m["video"].get("mime_type", "video/mp4"))
        elif m.get("video_note"):
            media = ("video", m["video_note"], "video/mp4")
        if media:
            kind, f, mime = media
            data = download(token, f["file_id"])
            if data is not None and kind == "audio" and "mpeg" not in mime:
                # Les vocaux Telegram sont en OGG/Opus, mal lu par la tablette : conversion en MP3.
                mp3 = to_mp3(data)
                if mp3:
                    data, mime = mp3, "audio/mpeg"
                else:
                    # Repli honnete : on garde l'OGG chiffre, la tablette dira s'il est illisible.
                    print("Vocal conserve en %s (conversion MP3 impossible)." % mime)
            if data is None:
                item["text"] = (text + " (fichier trop lourd pour le cadre)").strip()
                item["type"] = "text"
            else:
                name = "%s.bin" % f["file_unique_id"]
                with open(os.path.join(TG, name), "wb") as out:
                    out.write(enc(key, data))
                item.update(type=kind, file="data/tg/" + name, mime=mime)
                if f.get("duration"):
                    item["duration"] = int(f["duration"])
                if kind == "photo":
                    index["photos"].append({"id": item["id"], "file": item["file"], "from": who, "date": item["date"],
                                            "text": text})
        elif text:
            item["type"] = "text"
        else:
            continue
        if private:
            item["private"] = True
            say(token, cid, "Photo ajoutée au diaporama." if (only_frame and item.get("type") == "photo")
                else "Reçu : visible sur la tablette dans quelques minutes.")
        if only_frame and item.get("type") == "photo":
            changed = True
            continue
        index["messages"].append(item)
        changed = True

    # Menage : messages de plus de 2 jours, photos au-dela des 600 dernieres.
    today = dt.datetime.now(PARIS).date()
    keep_from = (today - dt.timedelta(days=2)).isoformat()
    before = len(index["messages"]) + len(index["photos"])
    index["messages"] = [x for x in index["messages"] if x["date"] >= keep_from]
    index["photos"] = index["photos"][-MAX_PHOTOS:]
    if len(index["messages"]) + len(index["photos"]) != before:
        changed = True
    used = {x.get("file") for x in index["messages"]} | {p["file"] for p in index["photos"]}
    for fn in os.listdir(TG):
        if fn.endswith(".bin") and fn != "index.bin" and "data/tg/" + fn not in used:
            os.remove(os.path.join(TG, fn))
            changed = True

    if changed or not os.path.exists(index_path):
        index["updated"] = dt.datetime.now(PARIS).isoformat()
        with open(index_path, "wb") as out:
            out.write(enc(key, json.dumps(index, ensure_ascii=False).encode()))
    # Surveillance : alerte le groupe si les donnees generees (meteo/actus/rugby)
    # datent de plus de 3 h. Etat dans tg_state.json, deja enregistre par le workflow.
    # Ne detecte pas une tablette eteinte/sans Wi-Fi (site statique, sans backend).
    if state.get("chat_id") is not None:
        try:
            import watchdog
            state["watchdog"] = watchdog.run(token, state["chat_id"], state.get("watchdog") or {})
        except Exception as e:
            print("Surveillance impossible : %s" % e)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f)
    print("%d mise(s) a jour lue(s), %d message(s), %d photo(s)." % (
        len(updates), len(index["messages"]), len(index["photos"])))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ECHEC", repr(e), file=sys.stderr)
        sys.exit(1)
