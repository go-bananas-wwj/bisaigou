'use strict';
const $=id=>document.getElementById(id);
const NS='http://www.w3.org/2000/svg';
const API='__PUBLIC_FEED__';
const LIVE='__STUDIO_URL__';
const CACHE='bsg:catalogue:v2', SAVED='bsg:favourites:v1';
const CATEGORIES=[
 ['ai','AI / 大模型','brain-circuit'],['hack','黑客松','terminal'],['tech','计算机','cpu'],['dev','软件开发','code-xml'],['data','算法 / 数据','chart-column'],['hardware','硬件 / 机器人','boxes'],['creative','设计 / 影像','palette'],['research','科研 / 教育','graduation-cap'],['money','商业 / 金融','landmark'],['security','网络安全','shield-check'],['health','医疗 / 健康','heart-pulse'],['xr','游戏 / XR','gamepad-2'],['other','综合创新','boxes']
];
const QUICK={cn:'国内可参加',cash:'现金奖励',soon:'7 天内截止',online:'纯线上'};
const SORTS=['recommended','latest','deadline'];
const CAT=Object.fromEntries(CATEGORIES.map(([key,title])=>[title,key]));
const fmt=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const DAY=86400000;
const getJson=(k,fallback)=>{try{return JSON.parse(localStorage.getItem(k))??fallback}catch{return fallback}};
const saveJson=(k,val)=>{try{localStorage.setItem(k,JSON.stringify(val));return true}catch{return false}};
const favorites=getJson(SAVED,[]);
const state={data:JSON.parse($('initial-catalogue').textContent),favorites:new Set(Array.isArray(favorites)?favorites:[]),saved:false,track:'',query:'',order:'recommended',filters:new Set(),expanded:false,limit:18,detail:null,offline:false};
const savedData=getJson(CACHE,null);
function valid(x){
 return x&&Number.isFinite(Date.parse(x.updated_at))&&Array.isArray(x.results)&&x.results.every(r=>r&&typeof r.id==='string'&&typeof r.name==='string'&&Array.isArray(r.tracks)&&safe(r.entry)&&safe(r.official)&&Number.isFinite(Date.parse(r.next_at)));
}
function safe(str){try{const u=new URL(str);return u.protocol==='https:'&&!u.username&&!u.password&&u.href}catch{return false}}
if(valid(savedData)&&Date.parse(savedData.updated_at)>Date.parse(state.data.updated_at))state.data=savedData;
function el(tag,cls='',txt=''){const n=document.createElement(tag);if(cls)n.className=cls;if(txt)n.textContent=txt;return n}
function icon(name){const svg=document.createElementNS(NS,'svg');svg.setAttribute('class','icon');svg.setAttribute('aria-hidden','true');const use=document.createElementNS(NS,'use');use.setAttribute('href','#i-'+name);svg.append(use);return svg}
for(const n of document.querySelectorAll('[data-icon]'))n.append(icon(n.dataset.icon));
function btn(cls,txt,fn,ic=''){
 const n=el('button',cls);n.type='button';if(ic)n.append(icon(ic));if(txt)n.append(txt);n.onclick=fn;return n;
}
function link(text,url,cls=''){
 const a=el('a',cls,text);if(safe(url)){a.href=url;a.target='_blank';a.rel='noopener noreferrer';a.append(icon('arrow-up-right'))}return a
}
function press(b,v){b.setAttribute('aria-pressed',String(v));return b}
let toastTimer;
function notify(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,2400)}
function getURL(){
 const p=new URLSearchParams(location.search);
 state.track=CATEGORIES.find(c=>p.get('track')===c[0])?.[0]||'';
 state.saved=p.get('view')==='saved';
 state.query=(p.get('q')||'').slice(0,120);
 state.order=SORTS.includes(p.get('sort'))?p.get('sort'):'recommended';
 state.filters=new Set(Object.keys(QUICK).filter(k=>p.get(k)==='1'));
 state.limit=18;
 $('sort').value=state.order;$('search').value=state.query;
}
function putURL(id=null){
 const url=new URL(location.href);
 const p=url.searchParams;
 for(const k of ['track','q','view','sort','event',...Object.keys(QUICK)])p.delete(k);
 if(state.track)p.set('track',state.track);
 if(state.query)p.set('q',state.query);
 if(state.saved)p.set('view','saved');
 if(state.order!=='recommended')p.set('sort',state.order);
 for(const k of state.filters)p.set(k,'1');
 if(id)p.set('event',id);
 try{history.replaceState(null,'',url.href)}catch{}
}
const nowCN=()=>new Date(Date.now()+8*3600000).toISOString().slice(0,10);
const asTime=r=>Date.parse(r.next_at);
function active(r){if(r.next_kind==="final")return false;return r.date_only?r.next_at.slice(0,10)>=nowCN():asTime(r)>Date.now()}
function ending(r){return asTime(r)-Date.now()<=7*DAY}
function inTrack(r,k){if(k==='tech')return r.tracks.some(t=>['ai','dev','data','hardware','security','xr'].includes(CAT[t]));return !k||(k==='hack'?r.hackathon:r.tracks.some(t=>CAT[t]===k))}
function online(r){return !/线下|到场|现场/.test(r.venue||'')&&/线上|在线/.test(r.venue||'')}
function normal(s){return s.normalize('NFKC').toLowerCase().replace(/[\s·_/—–-]/gu,'')}
function matches(r){
 if(state.saved&&!state.favorites.has(r.id))return false;
 if(state.filters.has('cn')&&!r.domestic||state.filters.has('cash')&&!r.cash||state.filters.has('soon')&&!ending(r)||state.filters.has('online')&&!online(r))return false;
 if(!state.query.trim())return true;
 const text=normal([r.name,r.title,r.organizer,r.short_host,r.venue,r.audience,r.award,r.source,r.task,r.focus,r.prize,...r.tracks,r.hackathon?'黑客松 hackathon':'',inTrack(r,'ai')?'人工智能 机器学习':'',inTrack(r,'tech')?'计算机':'',inTrack(r,'dev')?'编程 web 应用开发':''].filter(Boolean).join(' '));
 return state.query.trim().split(/\s+/).every(q=>text.includes(normal(q)))
}
function timeText(r){
 if(r.next_at.slice(11,16)==='00:00'&&!r.date_only&&r.next_at.endsWith('+08:00'))return new Date(asTime(r)+8*3600000-DAY).toISOString().slice(5,10).replace('-','/')+' 24:00';
 if(r.date_only)return r.next_at.slice(5,10).replace('-','/');
 return fmt.format(new Date(r.next_at)).replace('年','/').replace('月','/').replace('日','');
}
function timeLabel(r){
 if(r.registration&&r.registration===r.submission)return '报名及提交';
 return r.next_kind==='registration'?'报名':'投稿';
}
const issueKeys=(new URLSearchParams(location.search).get('picks')||'').split('.').slice(0,12);
const issueOrder=new Map(issueKeys.filter(k=>/^[a-f0-9]{20}$/.test(k)).map((k,i)=>[k,i]));
function sorted(rows){
 const inIssue=r=>issueOrder.get(r.id)??Infinity;
 return rows.sort((a,b)=>{
  if(state.order==='latest')return b.first_verified.localeCompare(a.first_verified)||asTime(a)-asTime(b)||a.name.localeCompare(b.name);
  if(state.order==='deadline')return asTime(a)-asTime(b)||a.name.localeCompare(b.name);
  if(!state.saved&&inIssue(a)!==inIssue(b))return inIssue(a)-inIssue(b);
  const priority=r=> (r.domestic?100:0)+(r.cash?20:0)+(r.hackathon||inTrack(r,'ai')||inTrack(r,'dev')?12:0)+(r.listing_only?0:4)-(r.region_note?20:0);
  return priority(b)-priority(a)||asTime(a)-asTime(b)||a.name.localeCompare(b.name);
 })
}
function filterChange(rebuild=true){
 state.limit=18;
 putURL();
 render(rebuild);
}
function choose(k){state.track=k===state.track?'':k;filterChange()}
function reset(all=false){
 state.track='';state.filters.clear();state.query='';state.order='recommended';state.expanded=false;
 if(all)state.saved=false;
 $('search').value='';$('sort').value='recommended';filterChange()
}
function trackChoices(base){
 const area=$('tracks');
 const activeKey=document.activeElement?.dataset.track;
 area.replaceChildren();
 const narrow=matchMedia('(max-width:760px)').matches;
 const max=narrow?4:7;
 function add(k,title,ic,count){
  const b=press(btn('track',title,()=>choose(k),ic),state.track===k);
  b.dataset.track=k;b.title=title+' · '+count+' 场';area.append(b)
 }
 add('','全部赛道','layers',base.length);
 CATEGORIES.forEach(([k,label,ic],i)=>{
    if(i>=max&&!state.expanded&&state.track!==k)return;
    add(k,label,ic,base.filter(r=>inTrack(r,k)).length)
 });
 const more=btn('track more',state.expanded?'收起':'更多赛道',()=>{state.expanded=!state.expanded;trackChoices(base);area.querySelector('.more').focus({preventScroll:true})});
 more.append(icon(state.expanded?'chevron-up':'chevron-down'));
 more.setAttribute('aria-expanded',String(state.expanded));area.append(more);
 if(activeKey!==undefined)Array.from(area.children).find(b=>b.dataset.track===activeKey)?.focus({preventScroll:true});
}
for (const [key,label] of Object.entries(QUICK)){
 const b=btn('option','',()=>{state.filters.has(key)?state.filters.delete(key):state.filters.add(key);filterChange()});
 b.dataset.key=key;
 const box=el('span','box');box.append(icon('check'));b.append(box,label);$('quick').append(b)
}
function favButton(r){
 const b=btn('save','',()=>{
   if(state.favorites.has(r.id))state.favorites.delete(r.id);else state.favorites.add(r.id);
   const saved=saveJson(SAVED,[...state.favorites]);
   const isOn=state.favorites.has(r.id);
   for(const bt of document.querySelectorAll('[data-star]'))if(bt.dataset.star===r.id)updateStar(bt,r);
   updateCount();
   if(!$('details').open)notify(!saved?'当前浏览器仅在本次打开期间保留收藏':isOn?'已加入我的收藏':'已取消收藏');
   if(state.saved)render()
 },'bookmark');
 b.dataset.star=r.id;updateStar(b,r);return b;
}
function updateStar(b,r){const on=state.favorites.has(r.id);press(b,on);b.title=on?'取消收藏':'收藏';b.setAttribute('aria-label',b.title+' '+r.title)}
function updateCount(){const count=state.data.results.filter(r=>active(r)&&state.favorites.has(r.id)).length;$('saveCount').textContent=count||''}
function host(r,full=false){
 const h=el('p','host');
 const org=full?r.organizer:r.short_host||r.organizer;
 const name=org?(r.host_label||'主办')+' · '+org:'主办方待核实 · '+r.source;
 h.append(icon('building-2'),el('span','name',name));h.title=r.organizer||name;return h
}
function tags(r,clickable=true){
 const box=el('div','tags');
 const titles=[...r.tracks];if(r.hackathon)titles.unshift('黑客松');
 for(const label of titles){
  const key=label==='黑客松'?'hack':CAT[label];
  const tag=clickable?press(btn('tag '+key,label,()=>{choose(key);scrollTopPage()}),key===state.track):el('span','tag '+key,label);
  if(clickable)tag.title='按「'+label+'」筛选';
  box.append(tag);
 }
 if(r.focus&&!titles.includes(r.focus))box.append(el('span','tag',r.focus));
 if(r.listing_only)box.append(el('span','tag region',r.region_note?'地区受限':'资格待核对'));
 return box
}
function prize(r,full=false){
 const box=el('div','prize'+(r.cash?'':' perk'));
 box.append(icon(r.cash?'trophy':'gift'),el('span','',full?r.award:r.prize||r.award));
 return box
}
function due(r){
 const node=el('div','time'+(ending(r)?' soon':''));
 node.append(icon('clock-3'),timeLabel(r)+'截止 '+timeText(r));
 node.title=r.date_only?'仅公布日期，以官网时区为准':'北京时间';
 return node
}
function action(r){
 const text=r.listing_only?'查看官网':r.next_kind==='registration'?'去报名':'去投稿';
 const a=link(text,issueOrder.has(r.id)&&!r.listing_only?r.official:r.entry,'external');a.setAttribute('aria-label',text+' · '+r.title);return a
}
function card(r){
 const article=el('article','card');
 article.dataset.event=r.id;
 const content=el('div','cardContent');
 const h=el('h3');
 const title=btn('titleButton',r.title,()=>openDetails(r));
 title.setAttribute('aria-haspopup','dialog');title.title=r.name;h.append(title);
 content.append(h,host(r),tags(r));
 const stats=el('div','numbers');stats.append(prize(r),due(r));
 const tools=el('div','tools');tools.append(favButton(r),action(r));
 article.append(content,stats,tools);
 article.onclick=e=>{if(!e.target.closest('a,button')&&!window.getSelection()?.toString())openDetails(r)};
 return article
}
function pair(dl,label,value){
 if(!value)return;
 dl.append(el('dt','',label),el('dd','',value))
}
function openDetails(r){
 const dialog=$('details'),content=$('detailContent');
 state.detail=r.id;putURL(r.id);
 $('detailKind').textContent=(r.domestic?'国内可参加':r.region_note||'地区资格待核对')+' · '+r.source;
 const title=el('h2','',r.title);title.id='detailTitle';
 content.replaceChildren(title,tags(r,false),host(r,true),prize(r,true));
 const dl=el('dl');
 if(normal(r.name)!==normal(r.title))pair(dl,'赛事全称',r.name);
 pair(dl,'比赛内容',r.task);
 pair(dl,'参赛条件',r.audience);
 pair(dl,'比赛形式',r.venue);
 pair(dl,timeLabel(r)+'截止',(r.next_at.slice(11,16)==='00:00'&&!r.date_only?new Date(asTime(r)+8*3600000-DAY).toISOString().slice(0,4):r.next_at.slice(0,4))+'/'+timeText(r)+(r.date_only?'（按平台日期，具体时刻以官网为准）':'（北京时间）'));
 if(r.submission&&r.registration&&r.submission!==r.registration)pair(dl,'投稿截止',fmt.format(new Date(r.submission)));
 pair(dl,'其他节点',r.stage);
 pair(dl,'首次收录',r.first_verified);
 content.append(dl);
 const links=el('div','detailLinks');
 const seen=new Set([r.entry]);
 for(const [name,url] of [['主办方说明',r.proof],['官方规则',r.official],['规则原文',r.listing_only?r.entry.replace(/\/$/,'')+'/rules':null],['线索来源',r.index]]){
   if(url&&safe(url)&&!seen.has(url)){seen.add(url);links.append(link(name,url))}
 }
 if(links.children.length)content.append(links);
 const copy=btn('secondary','复制链接',async()=>{
    try{await navigator.clipboard.writeText(LIVE+'?event='+encodeURIComponent(r.id));copy.textContent='链接已复制'}
    catch{const field=el('input','shareURL');field.readOnly=true;field.value=LIVE+'?event='+encodeURIComponent(r.id);field.setAttribute('aria-label','比赛链接');content.append(field);field.focus();field.select();copy.textContent='已选中链接'}
 });
 $('detailActions').replaceChildren(favButton(r),copy,action(r));dialog.showModal();dialog.scrollTop=0;
}
$('close').onclick=()=>$('details').close();
$('details').onclick=e=>{if(e.target===$('details')){const p=e.target.getBoundingClientRect();if(e.clientX<p.left||e.clientX>p.right||e.clientY<p.top||e.clientY>p.bottom)e.target.close()}};
$('details').onclose=()=>{state.detail=null;putURL()};
function scrollTopPage(){window.scrollTo({top:0,behavior:'instant'})}
function render(rebuild=true){
 const activeRows=state.data.results.filter(active);
 const base=activeRows.filter(matches);
 const list=sorted(base.filter(r=>inTrack(r,state.track)));
 state.lastActive=activeRows.length;
 if(rebuild)trackChoices(base);
 for(const button of $('quick').children)press(button,state.filters.has(button.dataset.key));
 press($('browse'),!state.saved);press($('saved'),state.saved);updateCount();
 const saved=state.saved;
 const filters=state.query||state.filters.size||state.track||state.order!=='recommended';
 $('reset').hidden=!filters;
 $('headline').replaceChildren(saved?'我的收藏':'黑客松',saved?'':el('span','','与 AI 赛事'));
 const date=fmt.format(new Date(state.data.updated_at));
 document.querySelector('.right').dataset.updated=date+' 更新';
 const stale=Date.now()-Date.parse(state.data.updated_at)>36*3600000;
 $('updated').textContent=date+' 更新 · 北京时间';
 $('updated').classList.toggle('cached',stale||state.offline);
 const total=list.length,local=list.filter(r=>r.domestic).length,paid=list.filter(r=>r.cash).length;
 $('summary').replaceChildren(el('strong','',String(total)),(filters||saved?' 场符合条件':' 场开放中')+'　·　国内可参加 '+local+' 场　·　现金奖励 '+paid+' 场');
 $('notice').hidden=!(state.offline||stale);
 if(!$('notice').hidden)$('notice').textContent=(state.offline?'正在显示保存的赛事表':'赛事表待刷新')+'，最近更新 '+date+'。报名以官方规则为准。';
 const target=$('results');target.replaceChildren();
 if(list.length){
   const track=CATEGORIES.find(([key])=>key===state.track);
   const count=!filters&&!saved?list.filter(r=>issueOrder.has(r.id)).length:0;
   function group(name,rows,total,note){
     if(!rows.length)return;
     const head=el('div','groupHead'),title=el('h2','',name);
     title.append(el('small','',total+' 场'));head.append(title,el('p','',note));target.append(head);
     const grid=el('div','eventList');
     for(const r of rows)grid.append(card(r));
     target.append(grid)
   }
   if(count)group('本期比赛',list.slice(0,count),count,'按文章顺序排列 · 仅显示仍开放的比赛');
   group(saved?'已收藏':track?track[1]:state.query||state.filters.size?'筛选结果':count?'更多比赛':'全部比赛',
     list.slice(count,state.limit),list.length-count,'点击比赛名看详情');
 }
 $('empty').hidden=total>0;
 $('emptyTitle').textContent=saved&&!filters?'还没有收藏进行中的比赛':'没有匹配的比赛';
 $('emptyMsg').textContent=saved&&!filters?'点击比赛旁的收藏图标，就能在这里找到它。':'试试其他赛道、主办方或放宽筛选条件。';
 $('end').hidden=total<5;$('more').hidden=list.length<=state.limit;
 if(!$('more').hidden)$('more').replaceChildren('查看更多比赛（还剩 '+(list.length-state.limit)+' 场）',icon('chevron-down'));
}
$('more').onclick=()=>{const previous=state.limit;state.limit+=18;render(false);document.querySelectorAll('.eventList .titleButton')[previous]?.focus({preventScroll:true})};
$('top').onclick=scrollTopPage;
$('browse').onclick=$('home').onclick=$('emptyReset').onclick=e=>{e.preventDefault();reset(true);scrollTopPage()};
$('saved').onclick=()=>{state.saved=true;reset();scrollTopPage()};
$('sort').onchange=e=>{state.order=e.target.value;filterChange()};
$('search').oninput=e=>{state.query=e.target.value.trim();filterChange()};
$('reset').onclick=()=>reset();
document.addEventListener('keydown',e=>{
 if(e.key==='/'&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&!$('details').open&&!e.target.closest('input,select,textarea,[contenteditable]')){e.preventDefault();$('search').focus()}
});
const small=matchMedia('(max-width:760px)');
small.addEventListener('change',()=>trackChoices(state.data.results.filter(active).filter(matches)));
async function refresh(){
 if(!API)return;
 if(state.busy)return;state.busy=true;
 const controller=new AbortController(),t=setTimeout(()=>controller.abort(),7000);
 try{
   const res=await fetch(API,{cache:'no-store',signal:controller.signal});
   if(!res.ok)throw Error('catalogue');
   const next=await res.json();
   if(!valid(next)||Date.parse(next.updated_at)<Date.parse(state.data.updated_at))throw Error('stale');
   if(JSON.stringify(next)!==JSON.stringify(state.data)){state.data=next;saveJson(CACHE,next);render()}
   if(state.offline){state.offline=false;render()}
 }catch{if(!state.offline){state.offline=true;render()}}
 finally{clearTimeout(t);state.busy=false;if(state.data.results.filter(active).length!==state.lastActive)render()}
}
getURL();render();
const linked=new URLSearchParams(location.search).get('event');
if(linked){
 const row=state.data.results.find(r=>r.id===linked&&active(r));
 if(row)openDetails(row);else notify('这场比赛已截止或下架')
}
window.addEventListener('online',refresh);
window.addEventListener('storage',e=>{if(e.key===SAVED){state.favorites=new Set(getJson(SAVED,[]));render()}});
refresh();setInterval(refresh,300000);
