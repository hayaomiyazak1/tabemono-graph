"use strict";
const root=document.querySelector("#view"), fmt=new Intl.NumberFormat("ja-JP",{maximumFractionDigits:2}), dateFmt=new Intl.DateTimeFormat("ja-JP",{timeZone:"Asia/Tokyo",year:"numeric",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const valid=v=>typeof v==="number"&&Number.isFinite(v), qty=v=>valid(v)?fmt.format(v):"—";
const rising=v=>!valid(v)||v===0?"zero":v>0?"up":"down";
const pct=v=>'<span class="'+rising(v)+'">'+(valid(v)?(v>0?"+":"")+fmt.format(v)+"%":"—")+"</span>";
const freq=f=>({daily:"日次",dekad:"旬別",weekly:"週次",monthly:"月次"}[f]||esc(f||"未確認"));
const modeName=m=>m==="wholesale"?"卸売":"小売";
function iso(v){const d=new Date(v);return v&&!Number.isNaN(+d)?dateFmt.format(d)+" JST":String(v??"未確認");}
function read(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback;}catch{return fallback;}}
function save(k,v){try{localStorage.setItem(k,JSON.stringify(v));}catch{}}
let saved=read("tg-watch",[]);if(!Array.isArray(saved))saved=[];
const watch=new Set(saved), st={mode:"retail",source:"",region:"",category:"",query:"",sort:"name",basis:"prev",range:"all",page:1};
let payload={series:[],sources:[]}, loadState="pending";
const sourceOf=s=>payload.sources.find(x=>x.id===s.source)||{};
const latestDate=s=>s.metrics?.latestDate||s.points?.at(-1)?.[0];
const latestPrice=s=>s.metrics?.latest??s.points?.at(-1)?.[1];
const m=(s,k)=>s.metrics?.[k];
const regionOf=s=>s.region||"地域未記載";
const safeHref=value=>{try{let u=new URL(value);return u.protocol==="https:"?esc(u.href):"";}catch{return "";}};
const sourceRef=(url,label)=>safeHref(url)?'<a href="'+safeHref(url)+'" target="_blank" rel="noopener noreferrer">'+label+'</a>':"";
const sourceLink=s=>safeHref(s.url)?'<a href="'+safeHref(s.url)+'" target="_blank" rel="noopener noreferrer">'+esc(s.name||s.id)+'</a>':esc(s.name||s.id||"未記載");
const href=s=>"#item/"+encodeURIComponent(s.id);
const normalizeSearch=text=>text.normalize("NFKC").toLowerCase().replace(/[ァ-ヶ]/g,c=>String.fromCharCode(c.charCodeAt(0)-96));
const aliases={"大根":"だいこん","白菜":"はくさい","玉ねぎ":"たまねぎ","たまねぎ":"玉葱","長ねぎ":"ながねぎ","長芋":"ながいも","牛肉":"ぎゅうにく","豚肉":"ぶたにく","鶏肉":"とりにく","鶏卵":"けいらん たまご","卵":"たまご","大葉":"おおば","鮭":"さけ しゃけ","鯖":"さば","鯵":"あじ","鰯":"いわし","鰤":"ぶり","鰹":"かつお","鱈":"たら","鮪":"まぐろ","海老":"えび","烏賊":"いか","蛸":"たこ","梨":"なし","桃":"もも"};
const searchText=s=>normalizeSearch([s.name,s.qualifier,s.category,s.region,s.unit,...Object.entries(aliases).filter(([key])=>s.name.includes(key)).map(([,word])=>word)].join(" "));
const distinct=a=>Array.from(new Set(a.filter(Boolean)));
const route=()=>{const [page,id]=location.hash.slice(1).split("/");try{return [page||"market",decodeURIComponent(id||"")];}catch{return ["market",""];}};
function star(s){return '<button class="watch-star" type="button" data-watch="'+esc(s.id)+'" aria-label="'+esc(s.name)+(watch.has(s.id)?"をウォッチから外す":"をウォッチに追加")+'" aria-pressed="'+watch.has(s.id)+'">'+(watch.has(s.id)?"★":"☆")+'</button>';}
function sampling(ps,n){if(ps.length<=n)return ps;return Array.from({length:n},(_,i)=>ps[Math.round(i*(ps.length-1)/(n-1))]);}
function spark(s){
 const ps=sampling((s.points||[]).filter(p=>valid(p[1])),30); if(ps.length<2)return '<span class="muted">—</span>';
 const vals=ps.map(p=>p[1]),lo=Math.min(...vals),hi=Math.max(...vals);
 const coords=ps.map((p,i)=>[(3+i*70/(ps.length-1)).toFixed(1),(hi===lo?12:21-18*(p[1]-lo)/(hi-lo)).toFixed(1)]);
 return '<svg class="spark" viewBox="0 0 76 24" aria-hidden="true"><polyline class="line" points="'+coords.map(p=>p.join(",")).join(" ")+'"/></svg>';
}
const comparisons={
 prev:{key:"previous",name:"前回公表比",short:"前回比"},
 yoy:{key:"yoy",name:"前年同期比",short:"前年比"},
 normal:{key:"normal",name:"平年比",short:"平年比"}
};
const headers={
 name:{label:"食材",asc:"name",desc:"nameDesc"},
 price:{label:"価格",asc:"priceUp",desc:"priceDown",first:"priceDown"},
 ...Object.fromEntries(Object.entries(comparisons).map(([key,c])=>[key,{label:c.short,asc:key+"Down",desc:key+"Up",first:key+"Up"}]))
};
function sortHead(key){
 const h=headers[key],asc=st.sort===h.asc,desc=st.sort===h.desc,active=asc||desc;
 return '<th role="columnheader" scope="col"'+(active?' aria-sort="'+(asc?'ascending':'descending')+'"':"")+'><button type="button" class="sort-head" data-column="'+key+'" aria-label="'+(comparisons[key]?.name||h.label)+'で並べ替え">'+h.label+' <span aria-hidden="true">'+(asc?'↑':desc?'↓':'↕')+'</span></button></th>';
}
function deltaCell(s,key){
 const c=comparisons[key],v=m(s,c.key),active=key===st.basis,extreme=active&&valid(v)&&Math.abs(v)>=10;
 return '<td role="cell" class="cell-'+key+(active?' compared':'')+'"><span class="mobile-label">'+c.short+'</span><span class="delta-value'+(extreme?' delta-strong '+rising(v):'')+'">'+(extreme?'<span aria-label="'+(v>0?'高騰':'値崩れ')+'">'+(v>0?'▲':'▼')+'</span> ':"")+pct(v)+'</span></td>';
}
function table(rows){
 if(!rows.length)return '<p class="empty">条件に合う食材はありません。</p>';
 return '<div class="table-wrap" role="region" aria-label="食材価格一覧" tabindex="-1"><table class="prices" role="table"><thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">保存</th>'+["name","price","prev","yoy","normal"].map(sortHead).join("")+'<th role="columnheader" scope="col">推移</th><th role="columnheader" scope="col">対象期</th></tr></thead><tbody role="rowgroup">'+rows.map(s=>'<tr role="row" data-series="'+esc(s.id)+'"><td role="cell" class="cell-save">'+star(s)+'</td><td role="cell" class="cell-title"><a class="food" href="'+href(s)+'">'+esc(s.name)+'</a><small title="'+esc(s.qualifier||"")+'">'+esc([regionOf(s),freq(s.frequency),s.qualifier].filter(Boolean).join(" · "))+'</small></td><td role="cell" class="cell-price"><strong>'+qty(latestPrice(s))+'</strong><span class="price-unit">'+esc(s.unit)+'</span></td>'+Object.keys(comparisons).map(k=>deltaCell(s,k)).join("")+'<td role="cell" class="cell-spark">'+spark(s)+'</td><td role="cell" class="cell-date">'+esc(period(s,latestDate(s)))+'</td></tr>').join("")+'</tbody></table></div>';
}
const pageSize=45;
function listings(rows){
 const total=Math.max(1,Math.ceil(rows.length/pageSize));
 st.page=Math.max(1,Math.min(st.page,total));
 const start=(st.page-1)*pageSize;
 return table(rows.slice(start,start+pageSize))+(total>1?'<div class="pager" aria-label="一覧ページ"><span>'+qty(start+1)+'–'+qty(Math.min(start+pageSize,rows.length))+' / '+qty(rows.length)+'</span><button type="button" data-page="prev"'+(st.page<=1?' disabled':'')+'>前へ</button><button type="button" data-page="next"'+(st.page>=total?' disabled':'')+'>次へ</button></div>':"");
}
function period(s,d){if(!d)return "—";if(s.frequency==="dekad")return String(d).slice(0,7)+" "+(d.slice(-2)==="10"?"上旬":d.slice(-2)==="20"?"中旬":"下旬");return s.frequency==="monthly"?String(d).slice(0,7):String(d);}
function options(xs,value,all){return (all?'<option value="">'+esc(all)+'</option>':"")+xs.map(x=>{const [id,name]=Array.isArray(x)?x:[x,x];return '<option value="'+esc(id)+'"'+(id===value?" selected":"")+'>'+esc(name)+"</option>";}).join("");}
const sorts=[["name","食材名：昇順"],["nameDesc","食材名：降順"],["priceDown","価格：高い順"],["priceUp","価格：低い順"],["prevUp","前回比：値上がり順"],["prevDown","前回比：値下がり順"],["yoyUp","前年同期比：高い順"],["yoyDown","前年同期比：低い順"],["normalUp","平年比：高い順"],["normalDown","平年比：低い順"]];
const select=(name,label,opts)=>'<label><span>'+label+'</span><select data-filter="'+name+'">'+opts+'</select></label>';
function trendSort(){
 return '<div class="trend-sort" role="group" aria-label="値動きの並べ替え">'+select("basis","比較基準",options(Object.entries(comparisons).map(([k,c])=>[k,c.name]),st.basis))
 +'<button type="button" class="trend-up" data-trend="Up" aria-pressed="'+(st.sort===st.basis+"Up")+'">↑ 高騰順</button>'
 +'<button type="button" class="trend-down" data-trend="Down" aria-pressed="'+(st.sort===st.basis+"Down")+'">↓ 値崩れ順</button></div>';
}
function setSort(value){
 st.sort=value;st.page=1;
 const key=Object.keys(comparisons).find(key=>value===key+"Up"||value===key+"Down");
 if(key)st.basis=key;
}
function seriesBase(w){return payload.series.filter(s=>s.mode===st.mode&&(!w||watch.has(s.id)));}
function currentRows(w){
 const q=normalizeSearch(st.query.trim());
 let rows=seriesBase(w).filter(s=>(!st.source||st.source===s.source)&&(!st.region||st.region===regionOf(s))&&(!st.category||st.category===s.category)&&(!q||searchText(s).includes(q)));
 const sort={priceDown:[latestPrice,-1],priceUp:[latestPrice,1],prevDown:[s=>m(s,"previous"),1],prevUp:[s=>m(s,"previous"),-1],yoyDown:[s=>m(s,"yoy"),1],yoyUp:[s=>m(s,"yoy"),-1],normalDown:[s=>m(s,"normal"),1],normalUp:[s=>m(s,"normal"),-1]}[st.sort];
 return rows.sort((a,b)=>{
   if(sort){const [get,dir]=sort,av=get(a),bv=get(b);if(valid(av)&&valid(bv)&&av!==bv)return dir*(av-bv);if(valid(av)!==valid(bv))return valid(av)?-1:1;}
   return (st.sort==="nameDesc"?-1:1)*a.name.localeCompare(b.name,"ja")||a.id.localeCompare(b.id);
 });
}
function stats(rows){return '<div class="stats" aria-label="カテゴリー別の前回公表比">'+distinct(rows.map(s=>s.category)).map(c=>{
 const rs=rows.filter(s=>s.category===c), vs=rs.map(s=>m(s,"previous"));
 return '<div class="stat"><h3>'+esc(c)+' <span class="muted">'+rs.length+'系列</span></h3><span class="down">↓ '+vs.filter(v=>valid(v)&&v<0).length+'</span><span class="up">↑ '+vs.filter(v=>valid(v)&&v>0).length+'</span><span class="zero">＝ '+vs.filter(v=>v===0).length+' / 比較なし '+vs.filter(v=>!valid(v)).length+'</span></div>';
 }).join("")+'</div>';}
function latestByRegion(rows){
 const dates=new Map();
 for(const s of rows){const key=s.source+"|"+s.region,d=latestDate(s);if(d&&d>(dates.get(key)||""))dates.set(key,d);}
 return dates;
}
function nextCheck(source){
 const schedules={daily:[[18,17,[]],[21,47,[]]],weekly:[[17,37,[2,3]]],monthly:[[9,23,[5]],[14,53,[5,6]]]};
 const times=source.id==="maff-produce-wholesale"?null:source.frequency==="dekad"?[[17,27,[]]]:schedules[source.frequency];if(!times)return source.id==="maff-produce-wholesale"?"手動のみ（接続制限）":"未確認";
 const now=Date.now(),tokyo=new Date(now+9*3600000),base=Date.UTC(tokyo.getUTCFullYear(),tokyo.getUTCMonth(),tokyo.getUTCDate());
 let next=[];
 for(let n=0;n<8;n++){const d=base+n*86400000;for(const [h,m,days] of times){if(days.length&&!days.includes(new Date(d).getUTCDay()))continue;const check=d+(h*60+m-540)*60000;if(check>now)next.push(check);}}
 return next.length?iso(Math.min(...next)):"未確認";
}
function rankings(rows){const dates=latestByRegion(seriesBase(false));return '<div class="ranks">'+[["値下がり","previous",1],["値上がり","previous",-1],["平年より割安","normal",1]].map(([title,k,dir])=>{
 const rs=rows.filter(s=>{const fresh=dates.get(s.source+"|"+s.region); return !fresh||typeof fresh!=="string"||!/^\d{4}-\d{2}/.test(fresh)||period(s,latestDate(s))===period(s,fresh);}).filter(s=>valid(m(s,k))&&dir*m(s,k)<0).sort((a,b)=>dir*(m(a,k)-m(b,k))).slice(0,3);
 return '<section class="panel"><h2>'+title+' <small class="muted">'+(k==="normal"?"平年比":"前回公表比")+'</small></h2>'+(rs.length?'<ol>'+rs.map(s=>'<li><div class="rank-line"><a href="'+href(s)+'">'+esc(s.name)+' <small class="muted">'+esc([regionOf(s),freq(s.frequency),period(s,latestDate(s))].join(' · '))+'</small></a>'+pct(m(s,k))+'</div></li>').join("")+'</ol>':'<span class="muted">該当なし</span>')+'</section>';
 }).join("")+'</div>';}
function releases(ids){
 const records=payload.sources.filter(s=>!ids||ids.includes(s.id));
 return '<section class="panel release"><h2>公表情報と次回取得確認</h2>'+records.map(s=>'<article><strong>'+sourceLink(s)+'</strong><div class="meta"><span>最新対象期：'+esc(s.latest||"未取得")+'</span><span>公表頻度：'+freq(s.frequency)+'</span><span>次回確認：'+esc(nextCheck(s))+'</span></div>'+(s.publishedAt?'<p class="muted">元データ公表日：'+esc(s.publishedAt)+'</p>':"")+(s.nextRelease?'<p class="muted">次回公表予定：'+esc(s.nextRelease)+'</p>':'')+(s.nextCheckBasis?'<p class="muted">'+esc(s.nextCheckBasis)+'</p>':'')+(s.checkedAt?'<p class="muted">収録データの最終更新：'+esc(iso(s.checkedAt))+'</p>':'')+'</article>').join("")+'</section>';
}
function market(w){
 const base=seriesBase(w), src=distinct(base.map(s=>s.source)), regional=base.filter(s=>!st.source||s.source===st.source), categorical=regional.filter(s=>!st.region||regionOf(s)===st.region), rows=currentRows(w);
 const heading=w?"ウォッチリスト":"食材の値段を、株価のように。";
 return '<div class="hero"><div><p class="eyebrow">TABEMONO GRAPH / '+(w?"WATCHLIST":"MARKET DATA")+'</p><h1>'+heading+'</h1><p>'+(w?"端末に保存した食材の価格を確認できます。":"公的統計から、食材のいまの値段と、季節を踏まえた値動きを。")+'</p></div><div class="modes" role="group" aria-label="価格種別">'+["retail","wholesale"].map(m=>'<button type="button" data-mode="'+m+'" aria-pressed="'+(st.mode===m)+'">'+modeName(m)+'価格</button>').join("")+'</div></div>'
 +(w?"":'<div id="overview">'+stats(rows)+rankings(rows)+'</div>')
 +'<section class="list" aria-labelledby="list-title"><div class="list-head"><h2 id="list-title">'+modeName(st.mode)+'価格一覧 <small class="muted" id="row-count">'+rows.length+'系列</small></h2>'+trendSort()+'<div class="controls">'+select("source","統計",options(src.map(id=>[id,payload.sources.find(s=>s.id===id)?.name||id]),st.source,"すべての統計"))+select("region","地域",options(distinct(regional.map(regionOf)),st.region,"すべての地域"))+select("category","カテゴリー",options(distinct(categorical.map(s=>s.category)),st.category,"すべての食材"))+select("sort","並べ替え",options(sorts,st.sort))+'<label><span>検索</span><input data-search type="search" placeholder="例：キャベツ" value="'+esc(st.query)+'"></label><button class="export" data-export type="button">表示中のCSV</button></div><p class="list-meta">▲・▼は選んだ基準で10%以上の上昇・下落。「—」は比較データなし'+(st.sort.startsWith("price")?"（価格順は表示単位が異なる場合も額面順）。":"。")+'</p></div><div id="table-body">'+listings(rows)+'</div></section>'
 +(w?"":releases(src));
}
const ranges=[["1","1か月"],["3","3か月"],["6","6か月"],["12","1年"],["36","3年"],["60","5年"],["all","全期間"]];
function cutoff(lastDate,r){
 const end=new Date(lastDate), start=new Date(+end), day=start.getUTCDate();
 start.setUTCDate(1); start.setUTCMonth(start.getUTCMonth()-Number(r));const last=new Date(Date.UTC(start.getUTCFullYear(),start.getUTCMonth()+1,0)).getUTCDate();
 start.setUTCDate(Math.min(last,day));
 return +start;
}
function filteredPoints(ps,r){return r==="all"||!ps.length?ps:ps.filter(p=>Date.parse(p[0])>=cutoff(ps.at(-1)[0],r));}
function chart(s){
 const all=(s.points||[]).filter(p=>valid(p[1])&&Number.isFinite(Date.parse(p[0]))),ps=filteredPoints(all,st.range);
 if(ps.length<2)return '<p class="empty">この期間の価格推移を描くための履歴が不足しています'+(ps.length===1?"（観測1件）":"")+"。</p>";
 const W=680,H=253,l=59,r=650,t=16,b=211, xmin=Date.parse(ps[0][0]),xmax=Date.parse(ps.at(-1)[0]),vals=ps.map(p=>p[1]);
 const normal=m(s,"normalPrice"),prior=m(s,"priorPrice");
 if(valid(normal))vals.push(normal);if(valid(prior))vals.push(prior);
 const low=Math.min(...vals),high=Math.max(...vals),pad=Math.max((high-low)*.08,low===high?Math.abs(high)*.03:0,.01),lo=Math.max(0,low-pad),hi=high+pad;
 const y=v=>b-(v-lo)/(hi-lo)*(b-t),x=d=>l+(Date.parse(d)-xmin)/(xmax-xmin||1)*(r-l);
 const limits={daily:10,weekly:16,dekad:18,monthly:45},groups=[[]];
 for(const p of ps){const group=groups.at(-1),prev=group.at(-1);if(prev&&(Date.parse(p[0])-Date.parse(prev[0]))/86400000>(limits[s.frequency]||45))groups.push([]);groups.at(-1).push(p);}
 const paths=groups.map(segment=>{const points=sampling(segment,350).map(p=>[x(p[0]).toFixed(2),y(p[1]).toFixed(2)].join(","));
   if(points.length===1){const [cx,cy]=points[0].split(",");return '<circle class="last-dot" cx="'+cx+'" cy="'+cy+'" r="3"/>';}
   return '<polyline class="line" points="'+points.join(" ")+'"/>';}).join("");
 const ticks=Array.from({length:5},(_,i)=>lo+(hi-lo)*i/4).map(v=>'<path class="grid" d="M'+l+' '+y(v)+'H'+r+'"/><text x="'+(l-5)+'" y="'+(y(v)+4)+'" text-anchor="end">'+qty(v)+'</text>').join("");
 const ref=(v,name,col)=>valid(v)?'<path class="normal-line" style="stroke:var('+col+')" d="M'+l+' '+y(v)+'H'+r+'"><title>'+name+' '+qty(v)+'</title></path>':"";
 const labels=[ps[0][0],ps.at(-1)[0]].map((d,i)=>'<text x="'+x(d)+'" y="'+(b+22)+'" text-anchor="'+(i?"end":"start")+'">'+esc(period(s,d))+'</text>').join("");
 const end=ps.at(-1), shortHistory=st.range!=="all"&&Date.parse(all[0][0])>cutoff(all.at(-1)[0],st.range);
 return (shortHistory?'<p class="meta">選択期間の一部は履歴がなく、収録されている期間のみ表示しています。</p>':'')+'<svg class="chart" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="'+esc(s.name)+'の価格推移 '+esc(s.unit)+'">'+ticks+ref(normal,"平年価格","--gold")+ref(prior,"前年同期","--muted")+paths+'<circle class="last-dot" cx="'+x(end[0])+'" cy="'+y(end[1])+'" r="4"><title>'+esc(end[0])+' '+qty(end[1])+'</title></circle>'+labels+'</svg><p class="meta"><span style="color:var(--chart)">━ 価格</span>'+(valid(normal)?'<span style="color:var(--gold)">┄ 最新期の平年価格 '+qty(normal)+' '+esc(s.unit)+'</span>':"")+(valid(prior)?'<span>┄ 最新期の前年同期価格 '+qty(prior)+' '+esc(s.unit)+'</span>':"")+'</p>';
}
function tile(label,body,sub){return '<div class="tile"><small>'+label+'</small><strong>'+body+'</strong>'+(sub?'<p class="meta">'+sub+'</p>':"")+'</div>';}
function reference(s,k,other){
 const p=m(s,k), detail=m(s,other);
 return (valid(p)?qty(p)+' '+esc(s.unit):"")+(detail?(valid(p)?" · ":"")+esc(detail):"");
}
function detail(s){
 const d=latestDate(s), src=sourceOf(s), ps=s.points||[];
 return '<div class="detail"><div class="row"><a href="#market">‹ 価格一覧</a><a href="#watch">ウォッチリスト</a></div><div class="hero"><p class="eyebrow">'+modeName(s.mode)+' / '+esc(s.category)+'</p><h1>'+esc(s.name)+'</h1><div class="meta"><span>'+esc(regionOf(s))+'</span><span>'+freq(s.frequency)+'</span><span>'+esc(s.qualifier)+'</span></div><div class="row">'+star(s)+'<button type="button" data-share>Xで共有</button><button type="button" data-copy>リンクをコピー</button><button type="button" data-export>価格履歴CSV</button><span id="copy-status" role="status"></span></div></div>'
 +'<div class="number-grid">'+tile("最新価格",qty(latestPrice(s))+' <small style="display:inline">'+esc(s.unit)+'</small>',esc(period(s,d)))+tile("前回公表比",pct(m(s,"previous")),m(s,"previousDate")?"比較期 "+esc(period(s,m(s,"previousDate"))):"")+tile("前年同期比",pct(m(s,"yoy")),reference(s,"priorPrice","priorBasis"))+tile("平年比",pct(m(s,"normal")),reference(s,"normalPrice","normalBasis"))+'</div>'
 +'<section class="panel chart-panel"><h2>価格推移 <small class="muted">'+esc(s.unit)+'</small></h2><div class="ranges" role="group" aria-label="チャート期間">'+ranges.map(([id,name])=>'<button type="button" data-range="'+id+'" aria-pressed="'+(st.range===id)+'">'+name+'</button>').join("")+'</div><div id="price-chart">'+chart(s)+'</div></section>'
 +'<div class="number-grid">'+tile("収録期間の最高値",qty(m(s,"max"))+" "+esc(s.unit),esc(period(s,m(s,"maxDate"))))+tile("収録期間の最安値",qty(m(s,"min"))+" "+esc(s.unit),esc(period(s,m(s,"minDate"))))+'</div>'
 +'<section class="panel"><h2>元データと対象期間</h2><p>出典：'+sourceLink(src)+'をもとに、たべものグラフが加工。</p><p>収録対象期：'+esc(period(s,ps[0]?.[0]))+' 〜 '+esc(period(s,d))+'（'+ps.length+'観測）</p><p>データ収録データの最終更新：'+esc(iso(src.checkedAt||payload.generatedAt))+'</p><p><a href="#sources">データ出典と計算方法</a></p></section></div>';
}
function about(sources){
 const bits='<section class="panel bodycopy"><h2>値動きの読み方</h2><ul><li>前回公表比：同じ出典・地域・規格の直前の観測との比較。等間隔とは限りません。</li><li>前年同期比：同じ時期の前年観測との比較。基準がある場合は食材詳細で表示します。</li><li>平年比：出典に平年価格があれば優先し、それ以外は同じ系列の過去5年の同時期平均を用います。5年そろわない場合は比較なしと表示します。</li><li>騰落率は（最新価格 ÷ 比較価格 − 1）× 100。値下がりは緑、値上がりは赤、変動なしはグレーです。カテゴリー表示は指数ではなく、前回公表比の騰落系列数です。</li><li>小売は店頭の調査価格、卸売は市場取引価格です。単位・規格・地域・頻度の違う系列は統合していません。観測がない日や月を架空値で埋めることはありません。</li></ul></section>';
 if(!sources)return '<div class="detail"><div class="hero"><p class="eyebrow">ABOUT</p><h1>たべものグラフについて</h1><p>食材の値段を、株価のように。</p></div><section class="panel bodycopy"><p>公的機関が公開する食材の価格を時系列で見られるサイトです。家庭での価格の目安には小売、より短い間隔での市場動向を見るには卸売を選んでください。</p><p>地域や品目によって実際の店頭価格と異なります。ウォッチリストは操作したブラウザーにのみ保存されます。</p></section>'+bits+'</div>';
 return '<div class="detail"><div class="hero"><p class="eyebrow">DATA SOURCES</p><h1>データ出典</h1><p>公的統計の観測単位を保ったまま表示しています。</p></div>'+payload.sources.map(s=>'<section class="panel bodycopy"><h2>'+sourceLink(s)+'</h2><p>'+esc(s.description||"")+'</p><p>出典：'+sourceLink(s)+'をもとに、たべものグラフが加工。</p><div class="meta">'+[sourceRef(s.licenseUrl,"利用条件"),sourceRef(s.archiveUrl,"過去データ")].filter(Boolean).join(" · ")+'</div><div class="meta"><span>公表頻度：'+freq(s.frequency)+'</span><span>直近の対象期：'+esc(s.latest||"未取得")+'</span><span>次回確認：'+esc(nextCheck(s))+'</span></div></section>').join("")+bits+'</div>';
}
function render(){
 const [page,id]=route();
 for(const a of document.querySelectorAll("[data-nav]")){if(a.dataset.nav===(page==="item"?"market":page))a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");}
 let s=page==="item"&&payload.series.find(s=>s.id===id);
 document.title=(s? s.name+'の価格推移 | ':page==="sources"?"データ出典 | ":page==="watch"?"ウォッチリスト | ":"")+"たべものグラフ | 食材の値段を、株価のように。";
 if(page==="about"||page==="sources"){root.innerHTML=about(page==="sources");return;}
 if(loadState!=="ready"){root.innerHTML='<p class="empty" role="status">'+(loadState==="pending"?"価格データを読み込み中…":'価格データを読み込めませんでした。 <button type="button" data-retry>再試行</button>')+'</p>';return;}
 if(page==="item"){root.innerHTML=s?detail(s):'<p class="empty">食材が見つかりません。 <a href="#market">価格一覧へ</a></p>';return;}
 root.innerHTML=market(page==="watch");
}
function csv(rows,s){
 const keys=s?["食材","統計","小売・卸売","地域","価格単位","対象期","価格"]:["食材","規格","統計","小売・卸売","地域","価格単位","対象期","価格","前回比 (%)","前年同期比 (%)","平年比 (%)"];
 const items=s?(s.points||[]).map(p=>[s.name,sourceOf(s).name||s.source,modeName(s.mode),regionOf(s),s.unit,p[0],p[1]]):rows.map(s=>[s.name,s.qualifier,sourceOf(s).name||s.source,modeName(s.mode),regionOf(s),s.unit,latestDate(s),latestPrice(s),m(s,"previous"),m(s,"yoy"),m(s,"normal")]);
 const quote=v=>'"'+String((typeof v==="string"&&/^[=+@\-\t\r]/.test(v)?"'":"")+(v??"")).replace(/"/g,'""')+'"';
 const object=URL.createObjectURL(new Blob(["\uFEFF"+[keys,...items].map(r=>r.map(quote).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8;"}));
 const a=document.createElement("a");a.href=object;a.download=s?"tabemono-history.csv":"tabemono-list.csv";a.click();setTimeout(()=>URL.revokeObjectURL(object),2000);
}
const theme=document.getElementById("theme"),themes=["auto","light","dark"];
let themeName=read("tg-theme","auto");if(!themes.includes(themeName))themeName="auto";
function applyTheme(){document.documentElement.dataset.theme=themeName;const labels={auto:"端末設定に合わせる",light:"ライト",dark:"ダーク"};theme.textContent={auto:"◐",light:"☀",dark:"☾"}[themeName];theme.setAttribute("aria-label","表示テーマを切り替え。現在："+labels[themeName]);theme.title=labels[themeName];}
applyTheme(); theme.addEventListener("click",()=>{themeName=themes[(themes.indexOf(themeName)+1)%3];save("tg-theme",themeName);applyTheme();});
root.addEventListener("change",e=>{const k=e.target.dataset.filter;if(k){const value=e.target.value;if(k==="sort"){setSort(value);}else if(k==="basis"){const active=["Up","Down"].find(dir=>st.sort===st.basis+dir);st.basis=value;if(active)setSort(value+active);}else{st[k]=value;}st.page=1;if(k==="source"){st.region="";st.category="";}if(k==="region")st.category="";render();root.querySelector('[data-filter="'+k+'"]')?.focus();}});
root.addEventListener("input",e=>{
 if(!e.target.matches("[data-search]"))return;st.query=e.target.value;st.page=1;
 const w=route()[0]==="watch",rows=currentRows(w);
 root.querySelector("#table-body").innerHTML=listings(rows);root.querySelector("#row-count").textContent=rows.length+"系列";
 const o=root.querySelector("#overview");if(o)o.innerHTML=stats(rows)+rankings(rows);
});
root.addEventListener("click",async e=>{
 const btn=e.target.closest("button");if(!btn)return;
 const [page,id]=route(),s=page==="item"?payload.series.find(s=>s.id===id):null,d=btn.dataset;
 if(d.trend){setSort(st.basis+d.trend);render();root.querySelector('[data-trend="'+d.trend+'"]')?.focus();return;}
 if(d.column){const h=headers[d.column];setSort(st.sort===h.asc?h.desc:st.sort===h.desc?h.asc:h.first||h.asc);render();root.querySelector('[data-column="'+d.column+'"]')?.focus();return;}
 if(d.mode){Object.assign(st,{mode:d.mode,source:"",region:"",category:"",query:"",page:1});render();root.querySelector('[data-mode="'+d.mode+'"]')?.focus();}
 if(d.watch){if(watch.has(d.watch))watch.delete(d.watch);else watch.add(d.watch);save("tg-watch",Array.from(watch));if(page==="watch"){render();root.querySelector('[data-mode][aria-pressed=true]')?.focus();}else{let current=payload.series.find(s=>s.id===d.watch);if(current){btn.outerHTML=star(current);Array.from(root.querySelectorAll("[data-watch]")).find(el=>el.dataset.watch===d.watch)?.focus();}}}
 if(d.page){st.page+=d.page==="next"?1:-1;const container=root.querySelector("#table-body");container.innerHTML=listings(currentRows(page==="watch"));const target=container.querySelector('[data-page="'+d.page+'"]:not([disabled])')||container.querySelector('.table-wrap');target?.focus({preventScroll:true});container.scrollIntoView({block:"nearest"});}
 if(d.range&&s){st.range=d.range;root.querySelectorAll("[data-range]").forEach(el=>el.setAttribute("aria-pressed",String(el.dataset.range===d.range)));root.querySelector("#price-chart").innerHTML=chart(s);}
 if("export"in d)csv(currentRows(page==="watch"),s);
 if("share"in d&&s){const u=new URL("https://twitter.com/intent/tweet");u.searchParams.set("text",s.name+"の価格推移｜たべものグラフ");u.searchParams.set("url",location.href);window.open(u.href,"_blank","noopener,noreferrer");}
 if("copy"in d){const output=root.querySelector("#copy-status");try{await navigator.clipboard.writeText(location.href);output.textContent="コピーしました";}catch{output.textContent="アドレスバーからURLをコピーできます。";}}
 if("retry"in d)load();
});
window.addEventListener("hashchange",()=>{if(route()[0]==="content")return;st.range="all";st.page=1;render();window.scrollTo({top:0});});
async function load(){loadState="pending";render();try{const res=await fetch("./data.json",{cache:"no-cache"});if(!res.ok)throw Error(res.status);const data=await res.json();if(!Array.isArray(data.series)||!Array.isArray(data.sources))throw Error("data");payload=data;loadState="ready";}catch(err){console.error("価格データの取得に失敗しました",err);loadState="error";}render();}
load();
