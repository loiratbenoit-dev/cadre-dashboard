"""Surveillance honnete du cadre : fraicheur des donnees generees cote serveur.

Limite assumee : la tablette est un site statique sans backend, elle n'envoie
aucun battement de coeur. Ce script ne peut donc pas savoir si l'ecran de
Papi et Mamie affiche encore le dashboard (Wi-Fi tombe, tablette eteinte...).
Il detecte en revanche l'arret de la chaine de generation : si les donnees
publiees (actualites / rugby, regenerees toutes les 30 min) datent de plus de
3 heures, le robot previent le groupe Telegram familial, une seule fois par
episode, puis signale le retablissement.

Appelee par telegram_sync.py a chaque passage (toutes les 5 min), l'etat
d'alerte vivant dans data/tg_state.json deja enregistre par son workflow :
aucun workflow supplementaire a creer. Peut aussi etre lancee seule.
Secret requis : TELEGRAM_TOKEN.
"""
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STATE = os.path.join(ROOT, "data", "watchdog_state.json")
TG_STATE = os.path.join(ROOT, "data", "tg_state.json")
PARIS = ZoneInfo("Europe/Paris")
STALE_AFTER = dt.timedelta(hours=3)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def parse_stamp(value):
    """Horodatage ISO des fichiers data/*.json -> datetime aware, ou None."""
    if not value:
        return None
    try:
        if value.endswith("Z"):
            return dt.datetime.fromisoformat(value[:-1]).replace(tzinfo=dt.timezone.utc)
        d = dt.datetime.fromisoformat(value)
        return d if d.tzinfo else d.replace(tzinfo=PARIS)
    except ValueError:
        return None


def data_stamps(root=ROOT):
    stamps = []
    for name in ("news.json", "rugby.json"):
        d = load_json(os.path.join(root, "data", name), {})
        s = parse_stamp(d.get("updated"))
        if s:
            stamps.append(s)
    return stamps


def decide(now, stamps, state):
    """Retourne (action, nouvel_etat) : action = None, 'alert' ou 'recovered'."""
    newest = max(stamps) if stamps else None
    stale = newest is None or (now - newest) > STALE_AFTER
    state = dict(state or {})
    if stale and not state.get("alerted"):
        state["alerted"] = True
        state["since"] = newest.isoformat() if newest else None
        return "alert", state
    if not stale and state.get("alerted"):
        return "recovered", {}
    return None, state


def send(token, chat_id, text):
    url = "https://api.telegram.org/bot%s/sendMessage?%s" % (
        token, urllib.parse.urlencode({"chat_id": chat_id, "text": text}))
    with urllib.request.urlopen(url, timeout=40) as r:
        j = json.loads(r.read())
    if not j.get("ok"):
        raise RuntimeError("Telegram sendMessage: %s" % j.get("description"))


def run(token, chat_id, state, now=None, stamps=None, sender=send):
    """Verifie et alerte si besoin. Retourne le nouvel etat a persister.

    Si l'envoi echoue, l'exception remonte et l'etat n'est pas avance :
    l'alerte sera retentee au prochain passage.
    """
    now = now or dt.datetime.now(PARIS)
    stamps = data_stamps() if stamps is None else stamps
    action, new_state = decide(now, stamps, state)
    newest = max(stamps) if stamps else None
    age = ("inconnue" if newest is None
           else "%.1f h" % ((now - newest).total_seconds() / 3600.0))
    print("Surveillance : donnees les plus recentes, age %s, action : %s" % (age, action))
    if action == "alert":
        sender(token, chat_id,
               "⚠️ Cadre de Papi et Mamie : les données du tableau de bord ne sont "
               "plus mises à jour depuis plus de 3 heures (âge des dernières : %s). "
               "La chaîne de génération semble arrêtée ; la tablette affiche "
               "peut-être des informations périmées. (Surveillance côté serveur : "
               "elle ne détecte pas une tablette éteinte ou sans Wi-Fi.)" % age)
    elif action == "recovered":
        sender(token, chat_id,
               "✅ Cadre de Papi et Mamie : les données du tableau de bord sont "
               "de nouveau à jour.")
    return new_state


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = load_json(TG_STATE, {}).get("chat_id")
    if not token or chat_id is None:
        print("TELEGRAM_TOKEN ou groupe familial inconnu : rien a faire.")
        return
    state = load_json(STATE, {})
    new_state = run(token, chat_id, state)
    if new_state != state:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(new_state, f)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ECHEC", repr(e), file=sys.stderr)
        sys.exit(1)
