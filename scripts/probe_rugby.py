import json, urllib.request
UA={"User-Agent":"Mozilla/5.0"}
def g(u): return json.loads(urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=30).read())
L=g("https://sports.core.api.espn.com/v2/sports/rugby/leagues?limit=200")
for it in L["items"]:
    lid=it["$ref"].split("/leagues/")[1].split("?")[0]
    try:
        j=g("https://site.api.espn.com/apis/site/v2/sports/rugby/%s/scoreboard?dates=2026"%lid)
        name=[l.get("name") for l in j.get("leagues",[])]
        fr=[e.get("date")+" "+e.get("name","") for e in j.get("events",[]) if "France" in e.get("name","")]
        print("L",lid,name,len(j.get("events",[])),fr[:12])
    except Exception as e: print("L",lid,"KO",e)
