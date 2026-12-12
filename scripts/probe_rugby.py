import json, urllib.request
UA={"User-Agent":"Mozilla/5.0"}
def get(u):
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=30).read(); print("OK",u,len(r)); return json.loads(r)
    except Exception as e:
        print("KO",u,e); return {}
def show(evs,tag):
    for e in evs:
        n=e.get("name") or e.get("shortName"); 
        if "France" not in json.dumps(e.get("competitions",[{}])[0].get("competitors",""))+str(n): continue
        c=e["competitions"][0]; st=c.get("status",e.get("status",{})).get("type",{}).get("description")
        sc=[(x["team"]["displayName"],x.get("score")) for x in c["competitors"]]
        bc=[b.get("names") for b in c.get("broadcasts",[])]
        print(tag,e["date"],n,st,sc,bc,c.get("venue",{}).get("fullName"))
for lg in ["180659","289234","164205"]:
    j=get("https://site.api.espn.com/apis/site/v2/sports/rugby/%s/teams/9/schedule"%lg); show(j.get("events",[]),"SCHED"+lg)
    j=get("https://site.api.espn.com/apis/site/v2/sports/rugby/%s/scoreboard?dates=20260101-20271231&limit=300"%lg); show(j.get("events",[]),"SB"+lg)
