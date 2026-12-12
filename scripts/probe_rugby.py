import json, urllib.request
UA={"User-Agent":"Mozilla/5.0"}
for u in ["https://site.web.api.espn.com/apis/site/v2/sports/rugby/teams/9/schedule",
          "https://site.api.espn.com/apis/site/v2/sports/rugby/teams/9/schedule",
          "https://site.api.espn.com/apis/common/v3/sports/rugby/teams/9/schedule",
          "https://site.web.api.espn.com/apis/common/v3/sports/rugby/athletes?team=9",
          "https://site.api.espn.com/apis/site/v2/sports/rugby/289234/scoreboard?dates=20261107",
          "https://site.api.espn.com/apis/site/v2/sports/rugby/289234/scoreboard?dates=20261114",
          "https://site.api.espn.com/apis/site/v2/sports/rugby/289234/scoreboard?dates=20260704",
          "https://sports.core.api.espn.com/v2/sports/rugby/leagues?limit=200"]:
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=30).read()
        j=json.loads(r); evs=j.get("events",[])
        print("OK",u,len(r),len(evs))
        for e in evs[:40]:
            if "France" in json.dumps(e)[:4000]: print("   FR",e.get("date"),e.get("name"),(e.get("league") or {}).get("name") if isinstance(e.get("league"),dict) else "")
        if "items" in j: print("   items",len(j["items"]), [i.get("$ref","")[-40:] for i in j["items"][:60]])
    except Exception as e: print("KO",u,e)
