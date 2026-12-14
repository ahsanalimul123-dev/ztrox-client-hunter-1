#!/usr/bin/env python3
"""
CLIENT HUNTER - Web version
client_hunter.py isi folder me hona chahiye.

    pip install flask requests
    python client_hunter_web.py
    Browser me kholo: http://127.0.0.1:5000
"""
import os
import re

from flask import Flask, jsonify, request, Response

import client_hunter as ch

app = Flask(__name__)


def _hist_path(cid):
    """Har visitor ki apni history, taake ek user ke results doosre se na chhupen."""
    cid = re.sub(r"[^a-zA-Z0-9]", "", cid or "")[:40] or "default"
    os.makedirs("history", exist_ok=True)
    return os.path.join("history", cid + ".json")


def _load_hist(cid):
    import json
    try:
        with open(_hist_path(cid), encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def _save_hist(cid, ids):
    import json
    with open(_hist_path(cid), "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f)


@app.post("/api/search")
def api_search():
    d = request.get_json(force=True)
    code = os.getenv("ACCESS_CODE", "")
    if code and (d.get("access_code") or "").strip() != code:
        return jsonify(error="Access code galat hai."), 403
    key = os.getenv("GOOGLE_API_KEY", "") or (d.get("api_key") or "").strip()
    if not key:
        return jsonify(error="Google API key set nahi hai."), 400
    ch.API_KEY = key
    link = (d.get("link") or "").strip()
    if not link:
        return jsonify(error="Google Maps link paste karo."), 400

    try:
        query, lat, lng, radius = ch.parse_maps_link(link)
        query = (d.get("query") or "").strip() or query
        if not query:
            return jsonify(error="Link se search term nahi mila. 'Search term' box me likho (e.g. dentist)."), 400

        grid = max(1, min(int(d.get("grid") or 1), 5))
        seen_ids, seen_phones, raw = set(), set(), []
        for clat, clng, crad in ch.grid_cells(lat, lng, radius, grid):
            for p in ch.search_cell(query, clat, clng, crad):
                pid = p.get("id")
                phone = re.sub(r"\D", "", p.get("internationalPhoneNumber", ""))
                if pid in seen_ids or (phone and phone in seen_phones):
                    continue
                if p.get("businessStatus") == "CLOSED_PERMANENTLY":
                    continue
                seen_ids.add(pid)
                if phone:
                    seen_phones.add(phone)
                raw.append(p)

        found_total = len(raw)
        cid = d.get("client_id", "")
        history = set() if d.get("include_seen") else _load_hist(cid)
        raw = [p for p in raw if p.get("id") not in history]

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=10) as pool:
            rows = list(pool.map(ch.build_row, raw))

        if d.get("only_no_website"):
            rows = [r for r in rows if r["has_website"] != "Yes"]

        _save_hist(cid, _load_hist(cid) | {r["place_id"] for r in rows})

        return jsonify(rows=rows, query=query, found_total=found_total)
    except SystemExit as e:
        return jsonify(error=str(e)), 400
    except Exception as e:
        return jsonify(error=f"Error: {e}"), 500


@app.get("/api/config")
def api_config():
    return jsonify(needs_key=not os.getenv("GOOGLE_API_KEY"),
                   needs_code=bool(os.getenv("ACCESS_CODE")))


@app.get("/")
def index():
    return Response(PAGE, mimetype="text/html")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Client Hunter</title>
<style>
:root{--bg:#0f1115;--card:#181b22;--line:#2a2f3a;--txt:#e8eaf0;--mut:#8b93a5;--acc:#ff7a1a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1300px;margin:0 auto;padding:24px 16px}
h1{margin:0 0 4px;font-size:26px}h1 span{color:var(--acc)}
.sub{color:var(--mut);margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:16px}
label{display:block;font-size:13px;color:var(--mut);margin-bottom:4px}
input[type=text],input[type=password],select{width:100%;padding:10px 12px;background:#0f1115;border:1px solid var(--line);border-radius:8px;color:var(--txt);font-size:14px}
.row{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));margin-bottom:12px}
.chk{display:flex;gap:16px;flex-wrap:wrap;margin:6px 0 14px;color:var(--txt);font-size:14px}
.chk label{display:flex;gap:6px;align-items:center;color:var(--txt);margin:0}
button{background:var(--acc);color:#111;border:0;padding:11px 20px;border-radius:8px;font-weight:700;font-size:15px;cursor:pointer}
button.sec{background:transparent;color:var(--txt);border:1px solid var(--line)}
button:disabled{opacity:.5;cursor:wait}
.bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.stat{background:#0f1115;border:1px solid var(--line);border-radius:8px;padding:6px 12px;font-size:13px}
.stat b{color:var(--acc)}
#err{color:#ff6b6b;margin-top:10px;white-space:pre-wrap}
.tw{overflow-x:auto;border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
th{background:#0f1115;color:var(--mut);position:sticky;top:0}
tr:hover td{background:#1d212a}
a{color:#6cb6ff;text-decoration:none}a:hover{text-decoration:underline}
.yes{color:#4ade80}.no{color:#ff6b6b}.part{color:#fbbf24}
.empty{color:var(--mut);padding:30px;text-align:center}
</style></head><body><div class="wrap">
<h1>Client <span>Hunter</span></h1>
<div class="sub">Google Maps ka link paste karo, duplicate-free leads nikalo: phone, website, social accounts.</div>

<div class="card">
  <div class="row" style="grid-template-columns:2fr 1fr">
    <div><label>Google Maps link (kisi bhi country ka)</label>
      <input type="text" id="link" placeholder="https://www.google.com/maps/search/restaurants+in+lahore/@31.52,74.35,13z"></div>
    <div><label id="fl">Google API key</label>
      <input type="password" id="code" placeholder="Access code" style="display:none">
      <input type="password" id="key" placeholder="Google API key (AIza...)" style="margin-top:6px"></div>
  </div>
  <div class="row">
    <div><label>Search term (optional, link ko override karta hai)</label>
      <input type="text" id="query" placeholder="e.g. dentist"></div>
    <div><label>Area coverage (zyada = zyada results)</label>
      <select id="grid"><option value="1">Normal (~60)</option><option value="2">Medium (2x2)</option>
      <option value="3">Large (3x3)</option><option value="4">XL (4x4)</option><option value="5">Max (5x5)</option></select></div>
  </div>
  <div class="chk">
    <label><input type="checkbox" id="nosite"> Sirf bina website wale</label>
    <label><input type="checkbox" id="seen"> Pichle runs ke businesses bhi dikhao</label>
  </div>
  <button id="go">Leads dhoondo</button>
  <div id="err"></div>
</div>

<div class="card" id="out" style="display:none">
  <div class="bar">
    <div class="stat">Total: <b id="s1">0</b></div>
    <div class="stat">Bina website: <b id="s2">0</b></div>
    <div class="stat">Phone wale: <b id="s3">0</b></div>
    <div class="stat">Social wale: <b id="s4">0</b></div>
    <input type="text" id="filter" placeholder="Filter (naam, city...)" style="max-width:240px">
    <button class="sec" id="csv">CSV download</button>
  </div>
  <div class="tw"><table><thead><tr id="head"></tr></thead><tbody id="body"></tbody></table></div>
</div>
</div>
<script>
const COLS=[["name","Naam"],["category","Category"],["phone","Phone"],["has_website","Website?"],["website","Website"],
["facebook","Facebook"],["instagram","Instagram"],["linkedin","LinkedIn"],["twitter","Twitter/X"],["youtube","YouTube"],
["tiktok","TikTok"],["whatsapp","WhatsApp"],["email","Email"],["address","Address"],["rating","Rating"],["maps_url","Maps"]];
const SOC=["facebook","instagram","linkedin","twitter","youtube","tiktok","whatsapp"];
const $=id=>document.getElementById(id);
let ROWS=[];
$("key").value=localStorage.getItem("ch_key")||"";
$("code").value=localStorage.getItem("ch_code")||"";
let CID=localStorage.getItem("ch_cid");
if(!CID){CID=Math.random().toString(36).slice(2)+Date.now().toString(36);localStorage.setItem("ch_cid",CID)}
fetch("/api/config").then(r=>r.json()).then(c=>{
  $("key").style.display=c.needs_key?"block":"none";
  $("code").style.display=c.needs_code?"block":"none";
  $("fl").textContent=c.needs_code?"Access code":"Google API key";
  $("fl").parentElement.style.display=(c.needs_key||c.needs_code)?"block":"none";
}).catch(()=>{});

function cell(r,k){
  const v=r[k];const td=document.createElement("td");
  if(v===""||v==null){td.textContent="-";td.style.color="#555";return td}
  if(k==="has_website"){td.textContent=v;td.className=v==="Yes"?"yes":(v==="No"?"no":"part");return td}
  if(/^https?:\/\//.test(String(v))){
    const a=document.createElement("a");a.href=v;a.target="_blank";a.rel="noopener";
    a.textContent=k==="maps_url"?"Open":String(v).replace(/^https?:\/\/(www\.)?/,"").slice(0,32);td.appendChild(a);return td}
  td.textContent=v;return td;
}
function render(){
  const f=$("filter").value.toLowerCase();
  const list=ROWS.filter(r=>!f||Object.values(r).join(" ").toLowerCase().includes(f));
  const body=$("body");body.innerHTML="";
  if(!list.length){body.innerHTML='<tr><td class="empty" colspan="'+COLS.length+'">Koi result nahi</td></tr>';return}
  list.forEach(r=>{const tr=document.createElement("tr");COLS.forEach(([k])=>tr.appendChild(cell(r,k)));body.appendChild(tr)});
}
function stats(){
  $("s1").textContent=ROWS.length;
  $("s2").textContent=ROWS.filter(r=>r.has_website!=="Yes").length;
  $("s3").textContent=ROWS.filter(r=>r.phone).length;
  $("s4").textContent=ROWS.filter(r=>SOC.some(k=>r[k])).length;
}
$("head").innerHTML=COLS.map(c=>"<th>"+c[1]+"</th>").join("");
$("filter").addEventListener("input",render);

$("go").onclick=async()=>{
  $("err").textContent="";
  const key=$("key").value.trim();if(key)localStorage.setItem("ch_key",key);
  const code=$("code").value.trim();if(code)localStorage.setItem("ch_code",code);
  $("go").disabled=true;$("go").textContent="Dhoond raha hoon... (thora wait)";
  try{
    const res=await fetch("/api/search",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({
      link:$("link").value,api_key:key,access_code:code,client_id:CID,query:$("query").value,grid:$("grid").value,
      only_no_website:$("nosite").checked,include_seen:$("seen").checked})});
    const d=await res.json();
    if(!res.ok){$("err").textContent=d.error||"Error";return}
    ROWS=d.rows;$("out").style.display="block";stats();render();
    if(!ROWS.length)$("err").textContent="Koi naya result nahi mila ("+d.found_total+" mile the, sab pehle dekhe ja chuke ya filter ho gaye).";
  }catch(e){$("err").textContent="Server se connect nahi hua: "+e}
  finally{$("go").disabled=false;$("go").textContent="Leads dhoondo"}
};

$("csv").onclick=()=>{
  if(!ROWS.length)return;
  const keys=Object.keys(ROWS[0]);
  const esc=v=>'"'+String(v??"").replace(/"/g,'""')+'"';
  const csv=[keys.join(",")].concat(ROWS.map(r=>keys.map(k=>esc(r[k])).join(","))).join("\n");
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));
  a.download="leads.csv";a.click();
};
</script></body></html>
"""

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    host = "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"
    print(f"Client Hunter chal raha hai -> http://127.0.0.1:{port}")
    app.run(host=host, port=port, debug=False)
