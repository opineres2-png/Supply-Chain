"""Build dashboard.html from the CSVs in ./Data.

Run:  python build_dashboard.py      (needs pandas)

The page holds only grouped totals. Customer names, streets, IDs and IP
addresses are never written to it. All definitions are listed in README.md.
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "Data"
OUT = ROOT / "dashboard.html"

# The logs rename these products' model year; everything else matches by name.
LOG_NAME_FIXES = {
    "adidas Brazuca 2017 Official Match Ball": "adidas Brazuca 2014 Official Match Ball",
    "Top Flite Women's 2017 XL Hybrid": "Top Flite Women's 2014 XL Hybrid",
    "TaylorMade 2017 Purelite Stand Bag": "TaylorMade 2014 Purelite Stand Bag",
}
# One day has about 17x normal traffic, so it would distort every web figure.
LOG_SPIKE_DAY = "2017-09-14"
MODES = ["Same Day", "First Class", "Second Class", "Standard Class"]
STATUS_LABELS = {
    "COMPLETE": "Complete", "PENDING_PAYMENT": "Pending payment",
    "PROCESSING": "Processing", "PENDING": "Pending", "CLOSED": "Closed",
    "ON_HOLD": "On hold", "SUSPECTED_FRAUD": "Suspected fraud",
    "CANCELED": "Cancelled", "PAYMENT_REVIEW": "Payment review",
}


def tidy(s):
    return s.str.replace(r"\s+", " ", regex=True).str.strip()


def load_orders():
    cols = {
        "Order Id": "order", "order date (DateOrders)": "date", "Market": "market",
        "Order Region": "region", "Customer Segment": "segment", "Shipping Mode": "mode",
        "Order Status": "status", "Type": "pay", "Delivery Status": "delivery",
        "Department Name": "dept", "Product Name": "product",
        "Order Item Discount Rate": "disc", "Days for shipping (real)": "real",
        "Days for shipment (scheduled)": "sched", "Late_delivery_risk": "late",
        "Sales": "gross", "Order Item Total": "net", "Order Profit Per Order": "profit",
    }
    d = pd.read_csv(DATA / "DataCoSupplyChainDataset.csv", encoding="latin-1",
                    usecols=list(cols)).rename(columns=cols)
    for c in ["market", "region", "segment", "mode", "status", "pay", "dept", "product"]:
        d[c] = tidy(d[c])
    d["status"] = d["status"].map(STATUS_LABELS)
    d["pay"] = d["pay"].str.capitalize()
    d["date"] = pd.to_datetime(d["date"], format="%m/%d/%Y %H:%M")
    d["m"] = (d["date"].dt.year - 2015) * 12 + d["date"].dt.month - 1
    d["disc"] = (d["disc"] * 100).round().astype(int)
    d["lines"] = 1
    d["lossLines"] = (d["profit"] < 0).astype(int)
    d["loss"] = -d["profit"].clip(upper=0)
    # Order-level measures sit on one row per order, so summing never double counts.
    first = ~d.duplicated("order")
    shipped = first & (d["delivery"] != "Shipping canceled")
    d["orders"] = first.astype(int)
    d["shipped"] = shipped.astype(int)
    d["lateN"] = (shipped & (d["late"] == 1)).astype(int)
    d["realN"] = d["real"].where(shipped, 0)
    d["schedN"] = d["sched"].where(shipped, 0)
    d["gap"] = d["real"] - d["sched"]
    return d


def load_logs():
    l = pd.read_csv(DATA / "tokenized_access_logs.csv", encoding="latin-1").drop_duplicates()
    l["product"] = tidy(l["Product"]).replace(LOG_NAME_FIXES)
    l["date"] = pd.to_datetime(l["Date"], format="%m/%d/%Y %H:%M")
    l["m"] = (l["date"].dt.year - 2015) * 12 + l["date"].dt.month - 1
    l["cart"] = l["url"].str.endswith("/add_to_cart").astype(int)
    l["views"] = 1
    return l[l["date"].dt.strftime("%Y-%m-%d") != LOG_SPIKE_DAY]


def build_data():
    d, l = load_orders(), load_logs()
    dims = {k: sorted(d[k].unique()) for k in ["market", "region", "segment", "status", "pay", "dept"]}
    dims["mode"] = MODES
    dims["product"] = sorted(set(d["product"]) | set(l["product"]))
    code = {k: {v: i for i, v in enumerate(vals)} for k, vals in dims.items()}
    for k in code:
        if k in d:
            d[k] = d[k].map(code[k]).astype(int)
    l["product"] = l["product"].map(code["product"]).astype(int)

    def cube(frame, keys, sums, money=()):
        g = frame.groupby(keys, as_index=False)[list(sums) + list(money)].sum()
        for c in money:                      # store cents as integers
            g[c] = (g[c] * 100).round().astype("int64")
        return {c: g[c].astype("int64").tolist() for c in g.columns}

    base = ["m", "market", "segment", "mode"]
    l["hour"] = l["date"].dt.hour
    l["day"] = l["date"].dt.strftime("%Y-%m-%d")
    sold = d.groupby("product")["date"].max()
    l["after"] = (l["date"] > l["product"].map(sold)).astype(int)   # views after the last sale
    prod_dept = d.groupby("product")["dept"].first()
    n = len(dims["product"])
    return {
        "dims": dims,
        "regionMarket": d.groupby("region")["market"].first().tolist(),
        "prodDept": [int(prod_dept.get(i, -1)) for i in range(n)],
        "lastSold": [sold[i].strftime("%Y-%m-%d") if i in sold.index else None for i in range(n)],
        "region": cube(d, base + ["region"],
                       ["orders", "shipped", "lateN", "realN", "schedN", "lines", "lossLines"],
                       ["gross", "net", "profit", "loss"]),
        "status": cube(d, base + ["status", "pay"], ["orders", "shipped", "lateN"], ["net", "profit"]),
        "product": cube(d, base + ["product"], ["lines", "lossLines"], ["net", "profit", "loss"]),
        "disc": cube(d, base + ["disc"], ["lines", "lossLines"], ["net", "profit"]),
        "gap": cube(d[d["shipped"] == 1], base + ["gap"], ["shipped"]),
        "webProduct": cube(l, ["m", "product"], ["views", "cart", "after"]),
        "webDay": cube(l.assign(d=l["date"].dt.day), ["m", "d"], ["views", "cart"]),
        "webHour": cube(l, ["m", "hour"], ["views", "cart"]),
    }


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Supply chain dashboard</title>
<style>
:root{color-scheme:light;--page:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--axis:#c2c2c2;
--s1:#257de0;--s2:#f47230;--mute:#b4b4b4;--border:rgba(11,11,11,.10)}
*{box-sizing:border-box}
html{scroll-behavior:smooth;scroll-padding-top:120px}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1240px;margin:0 auto;padding:0 24px}
header{padding:32px 0 20px}
h1{font-size:28px;line-height:1.2;margin:0 0 6px;font-weight:650}
h2{font-size:21px;margin:0 0 4px;font-weight:650}
h3{font-size:16px;line-height:1.35;margin:0;font-weight:600}
p{margin:0}
.sub{color:var(--ink2);max-width:75ch}
.bar{position:sticky;top:0;z-index:5;background:var(--page);border-bottom:1px solid var(--grid);padding:10px 0}
.filters{display:flex;flex-wrap:wrap;gap:10px;align-items:end}
.filters label{display:grid;gap:2px;font-size:12px;color:var(--ink2)}
select,button{font:inherit;font-size:14px;color:var(--ink);background:var(--surface);border:1px solid var(--axis);border-radius:6px;padding:6px 9px;min-height:34px}
button{cursor:pointer}button:hover,select:hover{border-color:var(--ink2)}
:focus-visible{outline:2px solid var(--s1);outline-offset:2px}
nav{display:flex;gap:18px;flex-wrap:wrap;margin-top:8px;font-size:14px}
nav a{color:var(--ink2);text-decoration:none;padding:2px 0}nav a:hover{color:var(--ink);text-decoration:underline}
section{padding:36px 0 8px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:16px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:18px 20px;min-width:0}
.wide{grid-column:1/-1}
.head{display:flex;justify-content:space-between;gap:12px;align-items:start}
.head button{font-size:12px;padding:2px 9px;min-height:28px;flex:none;color:var(--ink2)}
.desc{color:var(--ink2);font-size:13px;margin:2px 0 12px}
.note{color:var(--ink2);font-size:12.5px;margin-top:10px}
.tiles{display:grid;grid-template-columns:1.5fr repeat(4,1fr);gap:16px;margin-top:16px}
.tiles.four{grid-template-columns:repeat(4,1fr)}
.tile .k{font-size:13px;color:var(--ink2)}.tile .v{font-size:28px;font-weight:600;line-height:1.25}
.tile .v.hero{font-size:48px;line-height:1.1}.tile .d{font-size:12.5px;color:var(--ink2)}
.insights{margin:0;padding:0;list-style:none;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px 32px;margin-top:12px}
.insights b{display:block;font-weight:600}.insights span{color:var(--ink2);font-size:14px}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--ink2);margin-bottom:8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.hb{display:grid;grid-template-columns:minmax(90px,var(--lw,34%)) 1fr;gap:0 12px;font-size:13px;align-items:center}
.hb .r{display:contents}
.hb .l{overflow-wrap:anywhere;line-height:1.25;padding:4px 0}
.hb .t{padding:4px 0}
.hb .b{display:flex;align-items:center;gap:7px;min-height:14px;margin:2px 0}
.hb .b i{display:block;height:14px;border-radius:0 4px 4px 0;min-width:1px;flex:none}
.hb .r:hover i{filter:brightness(1.1)}
.hb .b span{white-space:nowrap;font-variant-numeric:tabular-nums}
svg{display:block;width:100%;overflow:visible}
svg text{font-size:12px;fill:var(--ink2)}svg text.val{fill:var(--ink);font-weight:600}
.scroll{overflow:auto;max-height:440px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:right;padding:6px 10px;border-bottom:1px solid var(--grid);font-variant-numeric:tabular-nums;white-space:nowrap}
th{position:sticky;top:0;background:var(--surface);color:var(--ink2);font-weight:500}
th:first-child,td:first-child{text-align:left;white-space:normal;min-width:120px;padding-left:0}
#tip{position:fixed;pointer-events:none;z-index:20;background:var(--surface);border:1px solid var(--axis);border-radius:8px;padding:8px 11px;font-size:13px;box-shadow:0 4px 14px rgba(0,0,0,.12);max-width:300px;display:none}
#tip .h{color:var(--ink2);margin-bottom:2px}#tip .x{display:flex;gap:7px;align-items:center}
#tip .x i{width:12px;height:3px;border-radius:2px;flex:none}#tip .x span{color:var(--ink2)}
.empty{color:var(--ink2);padding:28px 0}
footer{padding:36px 0 48px;color:var(--ink2);font-size:13px}footer li{margin:4px 0;max-width:90ch}
@media (max-width:900px){.grid,.insights{grid-template-columns:minmax(0,1fr)}.tiles,.tiles.four{grid-template-columns:1fr 1fr}.tiles .card:first-child:nth-last-child(odd){grid-column:1/-1}}
@media (max-width:600px){.wrap{padding:0 14px}.bar{position:static}html{scroll-padding-top:0}.filters label{flex:1 1 40%}.filters select{width:100%}.card{padding:14px}}
@media print{.bar,.head button{display:none}.card{break-inside:avoid}}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Supply chain dashboard</h1>
  <p class="sub">Orders placed January 2015 to January 2018. Sales are net of discounts unless stated. Headlines and figures update with the filters.</p>
</header>
</div>
<div class="bar"><div class="wrap">
  <div class="filters">
    <label>Period<select id="preset"></select></label>
    <label>From<select id="from"></select></label>
    <label>To<select id="to"></select></label>
    <label>Market<select id="market"></select></label>
    <label>Customer segment<select id="segment"></select></label>
    <label>Shipping mode<select id="mode"></select></label>
    <button id="reset" type="button">Reset filters</button>
  </div>
  <nav aria-label="Sections"><a href="#overview">Overview</a><a href="#delivery">Delivery performance</a><a href="#sales">Sales and profitability</a><a href="#risk">Order risk</a><a href="#web">Web demand vs sales</a></nav>
</div></div>
<main class="wrap">
  <section id="overview"><h2>Overview</h2>
    <div class="tiles" id="kpis"></div>
    <div class="card" style="margin-top:16px"><h3>Key insights</h3><ul class="insights" id="insights"></ul></div>
    <div class="grid" id="g-overview"></div></section>
  <section id="delivery"><h2>Delivery performance</h2><p class="sub">Excludes cancelled and suspected-fraud orders, which were never delivered.</p><div class="grid" id="g-delivery"></div></section>
  <section id="sales"><h2>Sales and profitability</h2><div class="grid" id="g-sales"></div></section>
  <section id="risk"><h2>Order risk</h2><p class="sub">Order status as recorded in the file. It shows no date for when a status last changed.</p><div class="tiles four" id="riskkpis"></div><div class="grid" id="g-risk"></div></section>
  <section id="web"><h2>Web demand vs sales</h2><p class="sub" id="webnote"></p><div class="grid" id="g-web"></div></section>
  <footer><h3>About the data</h3><ul>
    <li>Net sales are after item discounts. Totals include cancelled and suspected-fraud orders so they match the source file; Order risk shows them separately.</li>
    <li>An order is late when its actual shipping days exceed the scheduled days.</li>
    <li>From October 2017 the order file changes: new products appear and orders drop to about one line each. The file does not say why, so treat trends across that point with care.</li>
    <li>Most months hold orders from only one market. For example, LATAM appears from January to May 2015 and again from January to June 2017. Market and region totals are therefore not like-for-like.</li>
    <li>Web figures exclude duplicate log rows and 14 September 2017, which had about 17 times normal traffic.</li>
    <li>The web logs share no customer or order ID with the orders, so views and sales can be compared by product but not as a conversion rate.</li>
    <li>The files hold no inventory, supplier or freight cost data.</li></ul></footer>
</main>
<div id="tip" role="status"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const D=JSON.parse(document.getElementById("data").textContent),$=id=>document.getElementById(id);
const MN=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const LAST=36,BREAK=33,WEB0=32,WEB1=36,S1="var(--s1)",S2="var(--s2)",MUTE="var(--mute)";
const mName=m=>MN[m%12]+" "+(2015+Math.floor(m/12));
const st={from:0,to:LAST,market:-1,segment:-1,mode:-1};
/* ---------- formatting ---------- */
const num=n=>Math.round(n).toLocaleString("en-US");
const money=v=>{if(!isFinite(v))return"n/a";const a=Math.abs(v),s=v<0?"-":"";return s+(a>=999500?"$"+(a/1e6).toFixed(a>=99.95e6?0:a>=9.995e6?1:2)+"M":a>=1000?"$"+(a/1e3).toFixed(a>=99950?0:1)+"K":"$"+a.toFixed(0))};
const pct=(v,d=1)=>isFinite(v)?(v*100).toFixed(d)+"%":"n/a";
const compact=v=>v>=1e6?+(v/1e6).toFixed(2)+"M":v>=1e4?+(v/1e3).toFixed(1)+"K":num(v);
const dateName=s=>{if(!s)return"No sales on file";const[y,m,d]=s.split("-");return +d+" "+MN[m-1]+" "+y};
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const div=(a,b)=>b?a/b:NaN, sum=(a,f)=>a.reduce((s,x)=>s+f(x),0);
/* ---------- aggregation ---------- */
function agg(cube,key,web,from=st.from){
  const c=D[cube],skip=["m","market","segment","mode","region","status","pay","product","disc","gap","d","hour"];
  const ms=Object.keys(c).filter(k=>!skip.includes(k)),out=new Map(),n=c.m.length;
  for(let i=0;i<n;i++){
    if(c.m[i]<from||c.m[i]>st.to)continue;
    if(!web&&((st.market>=0&&c.market[i]!==st.market)||(st.segment>=0&&c.segment[i]!==st.segment)||(st.mode>=0&&c.mode[i]!==st.mode)))continue;
    const k=typeof key==="function"?key(c,i):key?c[key][i]:0;let o=out.get(k);
    if(!o){o={k};ms.forEach(x=>o[x]=0);out.set(k,o)}
    for(const x of ms)o[x]+=c[x][i];
  }
  const r=[...out.values()];
  r.forEach(o=>["gross","net","profit","loss"].forEach(x=>{if(x in o)o[x]/=100}));
  return r;
}
const byK=r=>r.sort((a,b)=>a.k-b.k), desc=(r,f)=>r.sort((a,b)=>f(b)-f(a));
const named=(r,dim)=>{r.forEach(o=>o.name=D.dims[dim][o.k]);return r};
/* ---------- tooltip ---------- */
const tip=$("tip");
function showTip(x,y,h,rows){
  tip.replaceChildren(el("div","h",h));
  rows.forEach(([label,val,col])=>{const r=el("div","x");if(col){const i=el("i");i.style.background=col;r.append(i)}r.append(el("b","",val),el("span","",label));tip.append(r)});
  tip.style.display="block";const b=tip.getBoundingClientRect();
  tip.style.left=Math.max(6,Math.min(x+14,innerWidth-b.width-8))+"px";
  tip.style.top=(y+b.height+18>innerHeight?y-b.height-10:y+14)+"px";
}
const hideTip=()=>tip.style.display="none";
addEventListener("scroll",hideTip,{passive:true});
/* ---------- card: headline, description, chart or table ---------- */
const tableOpen=new Set();
function card(parent,id,title,desc,draw,table,o={}){
  if(!table||!table.rows.length){title=desc;desc=""}
  const c=el("div","card"+(o.wide?" wide":""));c.id="c-"+id;
  const h=el("div","head"),body=el("div");h.append(el("h3","",title));c.append(h,el("p","desc",desc),body);$(parent).append(c);
  if(!table||!table.rows.length){body.append(el("p","empty",o.empty||"No orders match these filters."));return}
  const btn=el("button");btn.type="button";
  const paint=()=>{const t=tableOpen.has(id);btn.textContent=t?"Show chart":"Show table";btn.setAttribute("aria-label",btn.textContent+": "+title);body.replaceChildren();
    if(t)body.append(tableEl(table));else{draw(body);if(o.note)body.append(el("p","note",o.note))}};
  btn.onclick=()=>{tableOpen.has(id)?tableOpen.delete(id):tableOpen.add(id);hideTip();paint()};
  if(!o.tableOnly)h.append(btn);else{body.append(tableEl(table));if(o.note)body.append(el("p","note",o.note));return}
  paint();
}
function tableEl(t){const s=el("div","scroll"),tb=el("table"),hr=el("tr");s.tabIndex=0;t.cols.forEach(c=>{const th=el("th","",c);th.scope="col";hr.append(th)});const hd=el("thead");hd.append(hr);tb.append(hd);const b=el("tbody");t.rows.forEach(r=>{const tr=el("tr");r.forEach(v=>tr.append(el("td","",v)));b.append(tr)});tb.append(b);s.append(tb);return s}
const legend=items=>{const l=el("div","legend");items.forEach(([n,c])=>{const s=el("span"),i=el("i");i.style.background=c;s.append(i,n);l.append(s)});return l};
/* ---------- charts ---------- */
const NS="http://www.w3.org/2000/svg";
const sv=(t,a,x)=>{const e=document.createElementNS(NS,t);for(const k in a)e.setAttribute(k,a[k]);if(x!=null)e.textContent=x;return e};
function ticks(lo,hi){const raw=(hi-lo)/4||1,p=10**Math.floor(Math.log10(raw)),s=[1,2,2.5,5,10].map(k=>k*p).find(k=>k>=raw-1e-12);const a=[];for(let v=Math.floor(lo/s+1e-9)*s;v<hi+s*.999;v+=s)a.push(Math.abs(v)<1e-12?0:v);return a}
/* rows:[{name,v:[..],tip:[[label,value]]}] */
function hbars(box,rows,fmt,o={}){
  const cols=o.cols||[S1],max=Math.max(...rows.flatMap(r=>r.v),0)||1;
  if(o.legend)box.append(legend(o.legend));
  const g=el("div","hb");if(o.lw)g.style.setProperty("--lw",o.lw);
  rows.forEach(r=>{const w=el("div","r"),t=el("div","t");
    r.v.forEach((v,i)=>{const b=el("div","b"),f=el("i");f.style.width="calc((100% - 62px) * "+Math.max(0,v/max)+")";f.style.background=r.col||cols[i];b.append(f,el("span","",fmt(v)));t.append(b)});
    w.append(el("div","l",r.name),t);
    w.onpointermove=e=>showTip(e.clientX,e.clientY,r.name,r.tip);w.onpointerleave=hideTip;g.append(w)});
  box.append(g);
}
/* shared x/y frame for lines and columns */
function frame(box,vals,fmt,o){
  const W=Math.max(260,box.clientWidth),H=o.h||230,L=52,R=o.r||14,T=o.mark?26:14,B=26;
  const tk=ticks(Math.min(0,...vals),Math.max(...vals)||1),lo=tk[0],hi=tk[tk.length-1];
  const y=v=>T+(H-T-B)*(1-(v-lo)/(hi-lo)),s=sv("svg",{viewBox:`0 0 ${W} ${H}`,height:H,role:"img","aria-label":o.aria||"",tabindex:0});
  tk.forEach(v=>{s.append(sv("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),stroke:v===0?"var(--axis)":"var(--grid)"}),sv("text",{x:L-8,y:y(v)+4,"text-anchor":"end"},fmt(v)))});
  return{W,H,L,R,T,B,y,s};
}
/* keyboard and pointer share one readout */
function readout(f,n,xAt,pick,show,hide){
  let cur=-1;const at=(i,cx,cy)=>{cur=i;const r=f.s.getBoundingClientRect(),k=r.width/f.W;show(i,cx??r.left+xAt(i)*k,cy??r.top+40)};
  const off=()=>{cur=-1;hide();hideTip()};
  f.s.onpointermove=e=>{const r=f.s.getBoundingClientRect(),i=pick((e.clientX-r.left)*f.W/r.width);i<0||i>=n?off():at(i,e.clientX,e.clientY)};
  f.s.onpointerleave=off;f.s.onblur=off;
  f.s.onkeydown=e=>{const d=e.key==="ArrowRight"?1:e.key==="ArrowLeft"?-1:0;if(d){e.preventDefault();at(Math.max(0,Math.min(n-1,cur+d)))}};
}
/* series:[{name,col,v}] */
function line(box,labels,series,fmt,o={}){
  if(series.length>1)box.append(legend(series.map(s=>[s.name,s.col])));
  const f=frame(box,series.flatMap(s=>s.v),o.axis||fmt,{...o,r:20}),n=labels.length,pw=f.W-f.L-f.R;
  const x=i=>n<2?f.L+pw/2:f.L+pw*i/(n-1),step=Math.max(1,Math.ceil(n/(pw/72)));
  for(let i=0;i<n;i+=step)f.s.append(sv("text",{x:x(i),y:f.H-6,"text-anchor":"middle"},labels[i]));
  if(o.mark&&o.mark.i>0&&o.mark.i<n){const X=x(o.mark.i-.5),left=X>f.W/2;f.s.append(sv("line",{x1:X,x2:X,y1:f.T-8,y2:f.H-f.B,stroke:"var(--ink2)","stroke-width":1.5,"stroke-dasharray":"6 4"}),sv("text",{x:X+(left?-6:6),y:f.T-10,"text-anchor":left?"end":"start"},o.mark.text))}
  const hair=sv("line",{y1:f.T,y2:f.H-f.B,stroke:"var(--axis)",visibility:"hidden"});f.s.append(hair);
  const dots=series.map(s=>{f.s.append(sv("path",{d:s.v.map((v,i)=>(i?"L":"M")+x(i).toFixed(1)+" "+f.y(v).toFixed(1)).join(""),fill:"none",stroke:s.col,"stroke-width":2,"stroke-linejoin":"round","stroke-linecap":"round"}));
    const d=sv("circle",{r:4.5,fill:s.col,stroke:"var(--surface)","stroke-width":2,cx:x(n-1),cy:f.y(s.v[n-1])});f.s.append(d);return d});
  if(series.length===1)f.s.append(sv("text",{x:x(n-1)+(n<2?0:14),y:f.y(series[0].v[n-1])+(n>1&&series[0].v[n-1]<series[0].v[n-2]?20:-10),"text-anchor":n<2?"middle":"end",class:"val"},fmt(series[0].v[n-1])));
  const put=i=>dots.forEach((d,j)=>{d.setAttribute("cx",x(i));d.setAttribute("cy",f.y(series[j].v[i]))});
  readout(f,n,x,px=>n<2?0:Math.max(0,Math.min(n-1,Math.round((px-f.L)/pw*(n-1)))),(i,cx,cy)=>{hair.setAttribute("x1",x(i));hair.setAttribute("x2",x(i));hair.setAttribute("visibility","visible");put(i);showTip(cx,cy,(o.full||labels)[i],series.map(s=>[s.name,fmt(s.v[i]),s.col]))},()=>{hair.setAttribute("visibility","hidden");put(n-1)});
  box.append(f.s);
}
function columns(box,rows,fmt,o={}){
  const f=frame(box,rows.map(r=>r.v),o.axis||fmt,o),n=rows.length,band=(f.W-f.L-f.R)/n,w=Math.min(24,band-2),x=i=>f.L+band*(i+.5);
  const step=Math.ceil(n/((f.W-f.L-f.R)/(o.lab||34))),top=rows.reduce((b,r,i)=>r.v>rows[b].v?i:b,0);
  const bars=rows.map((r,i)=>{const y=f.y(Math.max(r.v,0)),h=Math.abs(f.y(r.v)-f.y(0)),q=Math.min(4,h,w/2),X=x(i)-w/2;
    const p=sv("path",{fill:r.col||S1,d:r.v>=0?`M${X} ${y+h}V${y+q}Q${X} ${y} ${X+q} ${y}H${X+w-q}Q${X+w} ${y} ${X+w} ${y+q}V${y+h}Z`:`M${X} ${y}V${y+h-q}Q${X} ${y+h} ${X+q} ${y+h}H${X+w-q}Q${X+w} ${y+h} ${X+w} ${y+h-q}V${y}Z`});f.s.append(p);
    if(i%step===0)f.s.append(sv("text",{x:x(i),y:f.H-6,"text-anchor":"middle"},r.name));
    if(o.all||i===top)f.s.append(sv("text",{x:x(i),y:y-5,"text-anchor":"middle",class:"val"},fmt(r.v)));return p});
  const clear=()=>bars.forEach(b=>b.style.filter="");
  readout(f,n,x,px=>Math.floor((px-f.L)/band),(i,cx,cy)=>{clear();bars[i].style.filter="brightness(1.12)";showTip(cx,cy,rows[i].full||rows[i].name,rows[i].tip)},clear);
  box.append(f.s);
}
function heat(box,rows,cols,get){
  const W=Math.max(260,box.clientWidth),L=88,h=26,H=rows.length*h+24,cw=(W-L)/cols.length,step=Math.max(1,Math.ceil(54/cw)),ramp=["#cce3fd","#9dc8f7","#6aabf1","#338ced","#2370cd","#1757ac"];
  const s=sv("svg",{viewBox:`0 0 ${W} ${H}`,height:H,role:"img","aria-label":"Net sales by market and month"}),max=Math.max(...rows.flatMap(x=>cols.map(m=>(get(m,x)||{net:0}).net)));
  rows.forEach((x,j)=>{s.append(sv("text",{x:0,y:j*h+17},x.n));cols.forEach((m,i)=>{const o=get(m,x),q=sv("rect",{x:L+i*cw+1,y:j*h+1,width:Math.max(1,cw-2),height:h-2,rx:2,fill:o?ramp[Math.min(5,Math.floor(o.net/max*6))]:"var(--page)"});
    q.onpointermove=e=>showTip(e.clientX,e.clientY,x.n+", "+mName(m.k),o?[["net sales",money(o.net)],["orders",num(o.orders)]]:[["","No orders"]]);q.onpointerleave=hideTip;s.append(q)})});
  cols.forEach((m,i)=>{if(i%step===0)s.append(sv("text",{x:L+i*cw+1,y:H-4},MN[m.k%12]+" ’"+String(2015+Math.floor(m.k/12)).slice(2)))});
  box.append(s);
}
/* ---------- tiles ---------- */
function tiles(id,list){$(id).replaceChildren(...list.map(([k,v,d,hero])=>{const c=el("div","card tile");c.append(el("div","k",k),el("div","v"+(hero?" hero":""),v),el("div","d",d));return c}))}
/* ---------- render ---------- */
function render(){
  hideTip();["g-overview","g-delivery","g-sales","g-risk","g-web","insights"].forEach(i=>$(i).replaceChildren());
  const T=agg("region")[0]||{net:0,gross:0,profit:0,orders:0,shipped:0,lateN:0,lines:0,lossLines:0,loss:0};
  const months=byK(agg("region","m")),modes=named(byK(agg("region","mode")),"mode");
  const regions=named(agg("region","region"),"region"),markets=named(desc(agg("region","market"),r=>r.net),"market");
  const prods=named(desc(agg("product","product"),r=>r.net),"product");
  const depts=named(desc(agg("product",(c,i)=>D.prodDept[c.product[i]]),r=>r.net),"dept");
  const disc=byK(agg("disc","disc")),gap=byK(agg("gap","gap"));
  const stat=named(desc(agg("status","status"),r=>r.net),"status");
  const bad=["Suspected fraud","Cancelled"].map(n=>D.dims.status.indexOf(n)),nP=D.dims.pay.length;
  const riskPay=[...new Set(agg("status",(c,i)=>c.status[i]*nP+c.pay[i]).filter(o=>bad.includes(Math.floor(o.k/nP))).map(o=>D.dims.pay[o.k%nP]))];
  const S=n=>stat.find(s=>s.name===n)||{net:0,orders:0,shipped:0,profit:0};
  const late=div(T.lateN,T.shipped),margin=div(T.profit,T.net);
  const filtered=st.market>=0||st.segment>=0||st.mode>=0;
  const pend=S("Pending payment"),fraud=S("Suspected fraud"),canc=S("Cancelled");
  tiles("kpis",[["Net sales",money(T.net),money(T.gross)+" before discounts",1],["Profit",money(T.profit),pct(margin)+" of net sales"],["Orders",num(T.orders),money(div(T.net,T.orders)||0)+" net per order"],["Late deliveries",pct(late),num(T.lateN)+" of "+num(T.shipped)+" orders"],["Losses on unprofitable lines",money(T.loss),pct(div(T.lossLines,T.lines))+" of order lines"]]);
  /* insights: each is shown only when the filtered data supports it */
  const ins=[],add=(b,s)=>{const l=el("li");l.append(el("b","",b),el("span","",s));ins.push(l)};
  const lateMode=r=>div(r.lateN,r.shipped),worst=[...modes].filter(r=>r.shipped).sort((a,b)=>lateMode(b)-lateMode(a))[0];
  if(worst)add(`${pct(late,0)} of deliveries are late`+(modes.length>1?`, led by ${worst.name} at ${pct(lateMode(worst),0)}`:""),`${worst.name} promises ${(worst.schedN/worst.shipped).toFixed(1)} days and takes ${(worst.realN/worst.shipped).toFixed(1)} on average. `+(worst.realN>worst.schedN?"Extend the promise or speed up the service.":"Late orders are offset by early ones, so look at consistency."));
  const spans=st.from<BREAK&&st.to>=BREAK&&st.market<0,pre=months.filter(m=>m.k<BREAK),lastM=months[months.length-1];
  const preAvg=div(sum(pre,m=>m.net),pre.length),drop=lastM?1-lastM.net/preAvg:0;
  if(spans&&pre.length&&drop>.05)add(`Monthly sales are ${pct(drop,0)} below their earlier average`,`${money(preAvg)} a month before October 2017, ${money(lastM.net)} in ${mName(lastM.k)}. The product range changes at the same point, so confirm whether the order file is complete.`);
  const top8=div(sum(prods.slice(0,8),p=>p.net),T.net);
  if(prods.length>8){const gone=prods.slice(0,8).filter(p=>D.lastSold[p.k]<"2017-11").length;add(`Eight products bring in ${pct(top8,0)} of net sales`,gone?`${gone===8?"All eight":gone+" of the eight"} ${gone>1?"have":"has"} no sales on file after October 2017. Check supply and listing status for each.`:"A supply problem with any one of them would show in total sales.")}
  if(T.loss)add(`${pct(div(T.lossLines,T.lines),0)} of order lines lose money, ${money(T.loss)} in total`,`Total profit is ${money(T.profit)}, so recovering a tenth of those losses would add ${pct(div(T.loss/10,Math.abs(T.profit)),0)}.`);
  if(pend.orders)add(`${money(pend.net)} of sales are still pending payment`,`${num(pend.orders)} orders, and ${pend.shipped===pend.orders?"all":num(pend.shipped)} of them have a delivery record. Check whether goods leave before payment clears.`);
  if(fraud.orders+canc.orders)add(`${money(fraud.net+canc.net)} sits in suspected-fraud and cancelled orders`,`${num(fraud.orders+canc.orders)} orders`+(riskPay.length===1?`, all paid by ${riskPay[0].toLowerCase()}. Start any payment checks there.`:"."));
  $("insights").replaceChildren(...ins);
  /* overview */
  const ml=months.map(m=>mName(m.k)),mk={i:months.findIndex(m=>m.k>=BREAK),text:"Product range changes"};
  const short=months.map(m=>MN[m.k%12]+" ’"+String(2015+Math.floor(m.k/12)).slice(2)),avgNet=div(T.net,months.length);
  const mt={cols:["Month","Orders","Net sales","Profit","Margin"],rows:months.map(m=>[mName(m.k),num(m.orders),"$"+num(m.net),"$"+num(m.profit),pct(div(m.profit,m.net))])};
  card("g-overview","sales-m",spans&&drop>.05?`Sales fell from ${money(preAvg)} a month to ${money(lastM.net)}`:`Net sales average ${money(avgNet)} a month`,"Net sales by order month",b=>line(b,short,[{name:"Net sales",col:S1,v:months.map(m=>m.net)}],money,{full:ml,mark:mk,aria:"Net sales by month"}),mt);
  card("g-overview","profit-m",`Profit averages ${money(div(T.profit,months.length)||0)} a month`,"Profit by order month",b=>line(b,short,[{name:"Profit",col:S1,v:months.map(m=>m.profit)}],money,{full:ml,mark:mk,aria:"Profit by month"}),mt);
  /* delivery */
  const dm=modes.filter(r=>r.shipped),A=r=>r.realN/r.shipped,P=r=>r.schedN/r.shipped,over=dm.filter(r=>A(r)-P(r)>.25);
  const dmTip=r=>[["promised",P(r).toFixed(1)+" days"],["actual average",A(r).toFixed(1)+" days"],["late",pct(lateMode(r))],["orders",num(r.shipped)]];
  const dmT={cols:["Shipping mode","Orders","Promised days","Actual days","Late"],rows:dm.map(r=>[r.name,num(r.shipped),P(r).toFixed(2),A(r).toFixed(2),pct(lateMode(r))])};
  const sc=dm.find(r=>r.name==="Second Class"),std=dm.find(r=>r.name==="Standard Class");
  card("g-delivery","promise",sc&&std&&Math.abs(A(sc)-A(std))<.15?"Second Class takes as long as Standard Class":over.length?`${over.map(r=>r.name).join(" and ")} run${over.length>1?"":"s"} over the promise`:"Average delivery time matches the promise","Average days to ship, promised and actual",b=>hbars(b,dm.map(r=>({name:r.name,v:[P(r),A(r)],tip:dmTip(r)})),v=>v.toFixed(1)+" days",{cols:[MUTE,S1],legend:[["Promised",MUTE],["Actual",S1]],lw:"26%"}),dmT);
  card("g-delivery","late-mode",worst?`${worst.name} is late ${pct(lateMode(worst),0)} of the time`:"Late rate by shipping mode","Share of orders delivered late, by shipping mode",b=>hbars(b,dm.map(r=>({name:r.name,v:[lateMode(r)],tip:dmTip(r)})),v=>pct(v,0),{lw:"26%"}),dmT);
  const gT=sum(gap,g=>g.shipped),gLab=k=>k===0?"On time":Math.abs(k)+(Math.abs(k)>1?" days ":" day ")+(k>0?"late":"early"),one=gap.filter(g=>g.k>=2);
  card("g-delivery","gap",one.length?`${pct(div(sum(one,g=>g.shipped),gT),0)} of orders arrive two or more days late`:"Delivery against promise","Share of orders by days early or late (0 is on time)",b=>columns(b,gap.map(g=>({name:(g.k>0?"+":"")+g.k,full:gLab(g.k),v:g.shipped/gT,col:g.k>0?S1:MUTE,tip:[["of orders",pct(g.shipped/gT)],["orders",num(g.shipped)]]})),v=>pct(v,0),{all:1,aria:"Orders by days early or late"}),{cols:["Against promise","Orders","Share"],rows:gap.map(g=>[gLab(g.k),num(g.shipped),pct(g.shipped/gT)])},{note:"Blue columns are late orders; gray are on time or early."});
  const lm=months.filter(m=>m.shipped),lv=lm.map(lateMode),lo=Math.min(...lv),hi=Math.max(...lv);
  card("g-delivery","late-m",lm.length>1&&pct(lo,0)===pct(hi,0)?`The late rate is ${pct(lo,0)} in every month`:lm.length>1?`The monthly late rate stays between ${pct(lo,0)} and ${pct(hi,0)}`:"Late rate by month","Share of orders delivered late, by order month",b=>line(b,lm.map(m=>MN[m.k%12]+" ’"+String(2015+Math.floor(m.k/12)).slice(2)),[{name:"Late",col:S1,v:lv}],v=>pct(v,0),{full:lm.map(m=>mName(m.k)),aria:"Late rate by month"}),{cols:["Month","Orders","Late orders","Late"],rows:lm.map(m=>[mName(m.k),num(m.shipped),num(m.lateN),pct(lateMode(m))])});
  const rg=desc(regions.filter(r=>r.shipped>=100),lateMode),rT=r=>[["late",pct(lateMode(r))],["orders",num(r.shipped)],["net sales",money(r.net)]];
  card("g-delivery","late-r",rg.length>1&&pct(lateMode(rg[0]),0)===pct(lateMode(rg[rg.length-1]),0)?`The late rate is ${pct(lateMode(rg[0]),0)} in every region`:rg.length>1?`Late rates run from ${pct(lateMode(rg[rg.length-1]),0)} in ${rg[rg.length-1].name} to ${pct(lateMode(rg[0]),0)} in ${rg[0].name}`:"Late rate by region","Share of orders delivered late, by destination region",b=>{const h=Math.ceil(rg.length/2),w=el("div");w.style.cssText="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:0 40px";b.append(w);const mx=lateMode(rg[0]);[rg.slice(0,h),rg.slice(h)].forEach(p=>{if(!p.length)return;const q=el("div");w.append(q);hbars(q,p.map(r=>({name:r.name,v:[lateMode(r)*1],tip:rT(r)})),v=>pct(v,0),{lw:"30%"});[...q.querySelectorAll(".b i")].forEach((f,i)=>f.style.width="calc((100% - 62px) * "+lateMode(p[i])/mx+")")})},{cols:["Region","Orders","Late","Net sales"],rows:rg.map(r=>[r.name,num(r.shipped),pct(lateMode(r)),money(r.net)])},{wide:1,empty:"No region has 100 or more orders under these filters.",note:"Regions with fewer than 100 orders in the selection are left out."});
  /* sales */
  const M=r=>div(r.profit,r.net),mTip=r=>[["net sales",money(r.net)],["profit",money(r.profit)],["margin",pct(M(r))]];
  const mTable=(n,rs)=>({cols:[n,"Net sales","Share of sales","Profit","Margin"],rows:rs.map(r=>[r.name,money(r.net),pct(div(r.net,T.net)),money(r.profit),pct(M(r))])});
  card("g-sales","market",markets.length>1?`${markets[0].name} and ${markets[1].name} bring in ${pct(div(markets[0].net+markets[1].net,T.net),0)} of net sales`:markets.length?`${markets[0].name} brings in ${money(markets[0].net)}`:"Net sales by market","Net sales by market",b=>hbars(b,markets.map(r=>({name:r.name,v:[r.net],tip:mTip(r)})),money,{lw:"26%"}),mTable("Market",markets),{note:"The file records each market in different months, so these totals reflect coverage as well as demand. See the month-by-month chart below."});
  card("g-sales","dept",depts.length?`${depts[0].name} is the largest department, with ${pct(div(depts[0].net,T.net),0)} of net sales`:"Net sales by department","Net sales by department",b=>hbars(b,depts.map(r=>({name:r.name,v:[r.net],tip:mTip(r)})),money,{lw:"30%"}),mTable("Department",depts));
  const nM=D.dims.market.length,cell=new Map(agg("region",(c,i)=>c.m[i]*nM+c.market[i]).map(o=>[o.k,o])),shown=D.dims.market.map((n,i)=>({n,i})).filter(x=>markets.some(m=>m.k===x.i));
  const solo=months.filter(m=>shown.filter(x=>cell.has(m.k*nM+x.i)).length===1).length;
  card("g-sales","cover",shown.length>1?`${solo} of ${months.length} months have orders from only one market`:"Months with orders from this market","Net sales by market and month (darker is higher, blank means no orders)",b=>heat(b,shown,months,(m,x)=>cell.get(m.k*nM+x.i)),{cols:["Month",...shown.map(x=>x.n)],rows:months.map(m=>[mName(m.k),...shown.map(x=>{const o=cell.get(m.k*nM+x.i);return o?money(o.net):"No orders"})])},{wide:1,note:"Avoid comparing markets over the same period or reading one market's trend as growth or decline. The file does not explain these gaps."});
  const t10=prods.slice(0,10),pT=r=>[...mTip(r),["last sold",dateName(D.lastSold[r.k])]];
  card("g-sales","prod",prods.length>8?`The top eight products make ${pct(top8,0)} of net sales`:"Net sales by product","Ten best-selling products by net sales",b=>hbars(b,t10.map(r=>({name:r.name,v:[r.net],tip:pT(r)})),money,{lw:"44%"}),{cols:["Product","Net sales","Profit","Margin","Last sold"],rows:prods.map(r=>[r.name,money(r.net),money(r.profit),pct(M(r)),dateName(D.lastSold[r.k])])},{note:"The table lists every product."});
  const ls=desc(prods.filter(p=>p.loss>0),r=>r.loss),lT=r=>[["lost on unprofitable lines",money(r.loss)],["of its lines lose money",pct(div(r.lossLines,r.lines))],["overall profit",money(r.profit)]];
  card("g-sales","loss",ls.length>5?`Five products carry ${pct(div(sum(ls.slice(0,5),r=>r.loss),T.loss),0)} of all losses`:"Losses by product","Money lost on unprofitable order lines, ten largest products",b=>hbars(b,ls.slice(0,10).map(r=>({name:r.name,v:[r.loss],tip:lT(r)})),money,{lw:"44%"}),{cols:["Product","Losses","Lines losing money","Overall profit"],rows:ls.map(r=>[r.name,money(r.loss),pct(div(r.lossLines,r.lines)),money(r.profit)])},{note:"These products may still be profitable overall. The table shows both."});
  const dv=disc.filter(d=>d.net>0).map(M);
  card("g-sales","disc",dv.length>1?`Margin ranges from ${pct(Math.min(...dv))} to ${pct(Math.max(...dv))} across discount levels`:"Margin by discount level","Profit as a share of net sales, by item discount",b=>columns(b,disc.map(d=>({name:d.k+"%",full:d.k+"% discount",v:M(d)||0,tip:[["margin",pct(M(d))],["of lines lose money",pct(div(d.lossLines,d.lines))],["order lines",num(d.lines)]]})),v=>pct(v),{axis:v=>pct(v,0),lab:40,aria:"Margin by discount level"}),{cols:["Discount","Order lines","Net sales","Margin","Lines losing money"],rows:disc.map(d=>[d.k+"%",num(d.lines),money(d.net),pct(M(d)),pct(div(d.lossLines,d.lines))])},{wide:1});
  /* risk */
  const oh=S("On hold"),pr=S("Payment review"),sub=s=>num(s.orders)+" orders, "+pct(div(s.net,T.net))+" of net sales";
  tiles("riskkpis",[["Pending payment",money(pend.net),sub(pend)],["On hold or in payment review",money(oh.net+pr.net),sub({orders:oh.orders+pr.orders,net:oh.net+pr.net})],["Suspected fraud",money(fraud.net),sub(fraud)],["Cancelled",money(canc.net),sub(canc)]]);
  const done=S("Complete").net+S("Closed").net,sT=r=>[["net sales",money(r.net)],["orders",num(r.orders)],["with a delivery record",num(r.shipped)]];
  card("g-risk","status",T.net?`Only ${pct(div(done,T.net),0)} of net sales come from complete or closed orders`:"Net sales by order status","Net sales by order status",b=>hbars(b,stat.map(r=>({name:r.name,v:[r.net],tip:sT(r),col:["Complete","Closed"].includes(r.name)?MUTE:S1})),money,{lw:"30%",legend:[["Open, held or cancelled",S1],["Complete or closed",MUTE]]}),{cols:["Status","Orders","With delivery record","Net sales","Share of sales"],rows:stat.map(r=>[r.name,num(r.orders),num(r.shipped),money(r.net),pct(div(r.net,T.net))])});
  const rm=new Map();[["Suspected fraud","f"],["Cancelled","c"]].forEach(([n,k])=>{const id=D.dims.status.indexOf(n);agg("status",(c,i)=>c.m[i]*10+c.status[i]).forEach(o=>{if(o.k%10===id){const m=Math.floor(o.k/10);rm.set(m,{...rm.get(m),[k]:o.orders})}})});
  const rf=months.map(m=>div((rm.get(m.k)||{}).f||0,m.orders)),rc=months.map(m=>div((rm.get(m.k)||{}).c||0,m.orders));
  card("g-risk","risk-m",`Suspected fraud averages ${pct(div(fraud.orders,T.orders)||0)} of orders and cancellations ${pct(div(canc.orders,T.orders)||0)}`,"Share of orders, by order month",b=>line(b,short,[{name:"Suspected fraud",col:S1,v:rf},{name:"Cancelled",col:S2,v:rc}],v=>pct(v),{full:ml,aria:"Suspected fraud and cancellations by month"}),{cols:["Month","Orders","Suspected fraud","Cancelled"],rows:months.map((m,i)=>[mName(m.k),num(m.orders),pct(rf[i]),pct(rc[i])])});
  /* web */
  const wd=agg("webDay",(c,i)=>c.m[i]*100+c.d[i],1).sort((a,b)=>a.k-b.k),none={empty:"Web logs cover September 2017 to January 2018 only. Widen the period to see them."};
  const wV=sum(wd,d=>d.views),wC=sum(wd,d=>d.cart);
  $("webnote").textContent="Web logs cover September 2017 to January 2018. Only the period filter applies here, because the logs do not record market, segment or shipping mode."+(filtered?" Your other filters are ignored in this section.":"");
  const dn=d=>(d.k%100)+" "+MN[Math.floor(d.k/100)%12],dy=d=>dn(d)+" "+(2015+Math.floor(d.k/1200));
  card("g-web","web-d",wd.length?`The site averages ${num(wV/wd.length)} views a day, and ${pct(wC/wV,0)} are add-to-cart`:"Daily web views","Product page views per day",b=>line(b,wd.map(dn),[{name:"Views",col:S1,v:wd.map(d=>d.views)},{name:"Add to cart",col:S2,v:wd.map(d=>d.cart)}],num,{full:wd.map(dy),aria:"Web views per day"}),{cols:["Day","Views","Add to cart"],rows:wd.map(d=>[dy(d),num(d.views),num(d.cart)])},{...none,note:"14 September 2017 is excluded as an outlier."});
  const wh=byK(agg("webHour","hour",1)),ev=sum(wh.filter(h=>h.k<6),h=>h.views),hl=k=>String(k).padStart(2,"0")+":00";
  card("g-web","web-h",wh.length?`Only ${pct(ev/wV,0)} of views happen between midnight and 06:00`:"Views by hour","Product page views by hour of day",b=>columns(b,wh.map(h=>({name:String(h.k),full:hl(h.k),v:h.views,tip:[["views",num(h.views)],["add to cart",pct(h.cart/h.views)]]})),compact,{aria:"Views by hour"}),{cols:["Hour","Views","Add-to-cart rate"],rows:wh.map(h=>[hl(h.k),num(h.views),pct(h.cart/h.views)])},none);
  const wp=named(desc(agg("webProduct","product",1),r=>r.views),"product"),aft=sum(wp,p=>p.after),noSale=r=>!D.lastSold[r.k];
  const ps=new Map(agg("product","product",1,Math.max(st.from,WEB0)).map(p=>[p.k,p]));
  const lost=r=>r.after+(noSale(r)?r.views:0),lostT=sum(wp,lost);
  const sale=r=>(ps.get(r.k)||{net:0}).net;
  card("g-web","web-p",wp.length?`${pct(lostT/wV,0)} of views went to products with no later sale on file`:"Views by product","Ten products with the most views after their last recorded sale",b=>hbars(b,desc([...wp],lost).slice(0,10).map(r=>({name:r.name,v:[lost(r)],tip:[["views after last sale",num(lost(r))],["all views",num(r.views)],["add to cart",pct(r.cart/r.views)],["last sold",dateName(D.lastSold[r.k])]]})),compact,{lw:"44%"}),{cols:["Product","Views after last sale","All views"],rows:desc([...wp],lost).map(r=>[r.name,num(lost(r)),num(r.views)])},{...none,note:"Either these products are still listed but unavailable, or their orders are missing from the file."});
  card("g-web","web-t","Product demand and sales side by side","Every product viewed in the period, most viewed first",null,{cols:["Product","Views","Add to cart","Net sales, same months","Last sold"],rows:wp.map(r=>[r.name,num(r.views),pct(r.cart/r.views),money(sale(r)),dateName(D.lastSold[r.k])])},{...none,tableOnly:1});
}
/* ---------- filters ---------- */
const opt=(s,v,t)=>{const o=el("option","",t);o.value=v;s.append(o)};
const PRE=[["All dates",0,LAST],["2015",0,11],["2016",12,23],["2017",24,35],["Before the range change (to Sep 2017)",0,32],["After the range change (from Oct 2017)",33,LAST],["Web log period (Sep 2017 to Jan 2018)",WEB0,WEB1]];
PRE.forEach((p,i)=>opt($("preset"),i,p[0]));opt($("preset"),"x","Custom");
for(let m=0;m<=LAST;m++){opt($("from"),m,mName(m));opt($("to"),m,mName(m))}
[["market","All markets"],["segment","All segments"],["mode","All modes"]].forEach(([k,t])=>{opt($(k),-1,t);D.dims[k].forEach((v,i)=>opt($(k),i,v));$(k).onchange=()=>{st[k]=+$(k).value;render()}});
function sync(){$("from").value=st.from;$("to").value=st.to;const i=PRE.findIndex(p=>p[1]===st.from&&p[2]===st.to);$("preset").value=i<0?"x":i;render()}
$("preset").onchange=e=>{const p=PRE[e.target.value];if(p){st.from=p[1];st.to=p[2]}sync()};
$("from").onchange=e=>{st.from=+e.target.value;if(st.to<st.from)st.to=st.from;sync()};
$("to").onchange=e=>{st.to=+e.target.value;if(st.from>st.to)st.from=st.to;sync()};
$("reset").onclick=()=>{Object.assign(st,{from:0,to:LAST,market:-1,segment:-1,mode:-1});["market","segment","mode"].forEach(k=>$(k).value=-1);sync()};
let w=innerWidth,t;addEventListener("resize",()=>{if(innerWidth!==w){w=innerWidth;clearTimeout(t);t=setTimeout(render,150)}});
sync();
</script>
</body>
</html>
"""


def main():
    data = json.dumps(build_data(), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    OUT.write_text(TEMPLATE.replace("__DATA__", data), encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
