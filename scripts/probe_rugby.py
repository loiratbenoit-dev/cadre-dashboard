import json, urllib.request, urllib.parse
UA={"User-Agent":"Mozilla/5.0"}
def get(u):
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=30).read()
        print("OK",u,len(r)); return r
    except Exception as e:
        print("KO",u,e); return b""
r=get("https://www.thesportsdb.com/api/v1/json/3/searchteams.php?t=France")
try:
    for t in json.loads(r).get("teams") or []:
        print("TEAM",t.get("idTeam"),t.get("strTeam"),t.get("strSport"),t.get("strLeague"))
except Exception as e: print(e)
for lid in ["180659","289234","164205","244293"]:
    r=get("https://site.api.espn.com/apis/site/v2/sports/rugby/%s/scoreboard"%lid)
    try:
        j=json.loads(r); print("LEAGUE",lid,[l.get("name") for l in j.get("leagues",[])], len(j.get("events",[])))
    except Exception as e: print(e)
r=get("https://site.api.espn.com/apis/site/v2/sports/rugby/180659/teams")
try:
    j=json.loads(r)
    for sp in j["sports"][0]["leagues"][0]["teams"]: print("ESPNTEAM",sp["team"]["id"],sp["team"]["displayName"])
except Exception as e: print(e)
get("https://news.google.com/rss/search?q=%22XV+de+France%22+rugby&hl=fr&gl=FR&ceid=FR:fr")
get("https://dwh.lequipe.fr/api/edito/rss?path=/Rugby/")
get("https://www.rugbyrama.fr/rss.xml")
