'use strict'
const $ = id => document.getElementById(id)
const {updated, rows, research} = JSON.parse($('fund-data').textContent)
const esc = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const icon = id => '<svg aria-hidden="true" class="icon"><use href="#i-'+id+'"/></svg>'
const scopes = {all:'全部基金',cn:'国内',cas:'中科院',world:'海外与国际合作'}
const filters = {phd:'在读博士',partner:'合作',firm:'企业',reimburse:'报销'}
const labels = {phd:'在读博士',partner:'须合作',firm:'企业可参与',reimburse:'校内或所内报销',soon:'7天内截止'}
const names = {cn:'国内开放基金与课题',world:'海外与国际合作',next:'即将开放',past:'已截止'}
const params = new URLSearchParams(location.search)
const picks = (params.get('picks')||'').split('.').filter(x=>/^[a-z0-9-]{1,32}$/.test(x)).slice(0,8)
let fromArticle=picks.length>0
let scope = Object.hasOwn(scopes,params.get('scope')) ? params.get('scope') : 'all'
let selected = new Set(Object.keys(labels).filter(k=>params.get(k)==='1'))
let saved = new Set(), onlySaved=false, active=null, toastTimer
const key='bsg-fund-bookmarks-v1'
try { saved = new Set(JSON.parse(localStorage.getItem(key)||'[]')) } catch {}
const day = 86400000
const cnTime = () => new Date(Date.now()+8*3600000).toISOString().slice(0,16)
const dateOnly = t => t.slice(0,10)
const days = r => (Date.parse(dateOnly(r.end))-Date.parse(dateOnly(cnTime())))/day
function state(r) {
  const now=cnTime()
  if(r.end.length===10 ? dateOnly(now)>r.end || (r.props.includes('提前') && dateOnly(now)===r.end) : now>=r.end) return 'past'
  if(r.start && (r.start>dateOnly(now)||(r.local_date && updated<r.start)))return 'next'
  return r.type==='world'?'world':'cn'
}
function deadline(r) {
  const d=r.end.replace('T',' '), status=state(r)
  if(status==='next'&&r.local_date&&r.start<=dateOnly(cnTime()))return '开放状态待刷新'
  if(status==='next') return r.start+(r.local_date?' 开放（英国）':r.id==='poland'?' 中方开放':' 开放')
  if(r.local_date)return d+' 截止（英国）'
  if(status==='past') return d+' 已截止'
  if(r.time24)return d+' 24:00 截止'
  if(r.props.includes('提前')) return d+' 之前'
  return d+({uk:' 预申请截止',poland:' 波方截止'}[r.id]||' 截止')
}
function notify(msg){
  $('toast').textContent=msg
  $('toast').hidden=false
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>$('toast').hidden=true,2300)
}
function saveBtn(r){
  const on=saved.has(r.id)
  return '<button class="save" data-save="'+r.id+'" aria-label="'+(on?'取消收藏':'收藏')+esc(r.title)+'" aria-pressed="'+on+'">'+icon('bookmark')+'</button>'
}
function outbound(url,label){
  return '<a class="external" href="'+esc(url)+'" rel="noopener noreferrer" target="_blank">'+label+icon('arrow-up-right')+'</a>'
}
const tagStyle={'人工智能':'ai','地球与空间':'data','生命与医学':'health','数理与光学':'hardware','生态环境':'ai','能源与材料':'money','智能装备':'dev','中科院':'ai','在读博士':'hack','先确认':'note','预申请':'note'}
function card(r) {
  const meta=[...(r.type==='cas'?['中科院']:[]), ...r.tags, ...r.props.filter(p=>p!=='提前').map(p=>({合作:'须合作',报销:'凭据报销',企业:'企业可参与'}[p]||p))]
  if(r.checked && (r.retained || r.checked!==updated))meta.unshift('上次核验 '+r.checked.slice(5))
  else if(r.first_seen===updated && r.new_today)meta.unshift('今日新增')
  const chips=meta.map(t=>'<span class="tag '+(tagStyle[t]||'')+'">'+esc(t)+'</span>').join('')
  const urgent=days(r)<=7 && state(r)!=='past'
  return '<article class="card" data-open="'+r.id+'"><div class="cardContent"><div class="tags">'+chips+'</div>'+
    '<h3><button class="titleButton">'+esc(r.title)+'</button></h3><p class="host">'+esc(r.host)+'</p></div>'+
    '<div class="numbers"><div class="prize">'+esc(r.value)+'</div><div class="time '+(urgent?'soon':'')+'">'+icon('clock-3')+deadline(r)+'</div></div>'+
    '<div class="tools">'+saveBtn(r)+'<button class="external">看条件 '+icon('chevron-down')+'</button></div></article>'
}
function urlFor(id){
  const url=new URL(location.href)
  url.search=''
  if(id)url.searchParams.set('id',id)
  else {
    if(fromArticle)url.searchParams.set('picks',picks.join('.'))
    if(scope!=='all')url.searchParams.set('scope',scope)
    selected.forEach(k=>url.searchParams.set(k,'1'))
    if($('q').value)url.searchParams.set('q',$('q').value)
    if($('range').value)url.searchParams.set('field',$('range').value)
  }
  return url.href
}
function updateURL(id){
  if(specialView)return;
  try { history.replaceState(null,'',urlFor(id)) }catch {}
}
function weekly(matches){
  const section=$('week')
  const ids=fromArticle ? [...new Set(picks)] : []
  section.hidden=!ids.length
  if(!ids.length){section.innerHTML='';return matches}
  const chosen=ids.map(id=>matches.find(r=>r.id===id)).filter(r=>r && state(r)!=='past')
  const lost=ids.length-chosen.length
  section.innerHTML='<div class="groupHead"><h2>本期开放基金<small>'+chosen.length+' 份</small></h2><button id="clearWeek">查看全部基金 ↗</button></div>'+
    (chosen.length?'<div class="eventList">'+chosen.map(card).join('')+'</div>':'')+
    (lost?'<p class="hint expired">另有 '+lost+' 份已截止或需要复核，以下是当前可查的其他项目。</p>':'')
  return matches.filter(r=>!ids.includes(r.id))
}
function render(){
  const live=rows.filter(r=>['world','cn'].includes(state(r)))
  $('summary').innerHTML='受理中 <strong>'+live.length+'</strong> 份指南　国内 '+live.filter(r=>state(r)==='cn').length+' · 海外与合作 '+live.filter(r=>state(r)==='world').length+'　'+updated.slice(5).replace('-','/')+' 更新'
  $('scope').innerHTML=Object.entries(scopes).map(([k,v])=>'<button class="track" data-scope="'+k+'" aria-pressed="'+(scope===k)+'">'+v+'</button>').join('')
  $('checks').innerHTML=Object.entries(labels).map(([k,v])=>'<button class="option" data-filter="'+k+'" aria-pressed="'+selected.has(k)+'"><span class="box">'+icon('check')+'</span>'+v+'</button>').join('')
  $('all').setAttribute('aria-pressed',String(!onlySaved))
  $('saved').setAttribute('aria-pressed',String(onlySaved))
  $('saveCount').textContent=rows.filter(r=>saved.has(r.id)).length||''
  const q=$('q').value.trim().toLowerCase().replaceAll('中国科学院','中科院').split(/\s+/)
  const matches=rows.filter(r=>{
    if(onlySaved&&!saved.has(r.id))return false
    if(scope!=='all'&&scope!==r.type&&!(scope==='cn'&&r.type==='cas'))return false
    if($('range').value&&!r.tags.includes($('range').value))return false
    if(![...selected].every(k=>k==='soon'?days(r)<=7&&days(r)>=0&&state(r)!=='past':r.props.includes(filters[k])))return false
    const words=[r.title,r.host,r.money,r.how,r.who,...r.tags,...r.props,'开放基金 开放课题'].join(' ').toLowerCase().replaceAll('人工智能','人工智能 ai')
    return q.every(w=>words.includes(w))
  })
  $('result').textContent=matches.filter(r=>state(r)!=='past').length+' 份未截止'
  $('notice').textContent=(Date.parse(dateOnly(cnTime()))-Date.parse(updated)>7*day)?'本页为 '+updated+' 的核验快照。请到资助方官网确认最新安排。':''
  const remaining=weekly(matches)
  $('list').innerHTML=Object.entries(names).map(([k,v])=>{
    const group=remaining.filter(r=>state(r)===k)
    if(!group.length)return ''
    const head='<h2>'+v+'<small>'+group.length+' 份</small></h2>'
    const body='<div class="eventList">'+group.map(card).join('')+'</div>'
    if(k==='past')return '<details '+(onlySaved?'open':'')+'><summary class="groupHead">'+head+'　展开查看</summary>'+body+'</details>'
    return '<section><div class="groupHead">'+head+'<p>按时间排序 · 默认北京时间</p></div>'+body+'</section>'
  }).join('')||(fromArticle?'':'<div class="empty"><h2>'+(onlySaved?'没有符合条件的收藏':'没有符合条件的项目')+'</h2><p>可以切换方向或清空筛选条件。</p><button class="secondary" id="clear">查看全部</button></div>')
  updateURL(active?.id)
}
function detail(r) {
  active=r
  $('detailContent').innerHTML='<h2 id="detailTitle">'+esc(r.title)+'</h2><p class="host">'+esc(r.host)+'</p>'+
    '<div class="prize">'+deadline(r)+'</div><dl>'+[['申请资格',r.who],['研究经费',r.money],['提交要求',r.how]].map(([k,v])=>'<dt>'+k+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>'+
    (r.extra?'<p><a href="'+esc(r.extra)+'" target="_blank" rel="noopener noreferrer">'+(r.id==='uk'?'英方预申请入口':r.id==='poland'?'波方申报指南':'官方申请日历')+' ↗</a></p>':'')+
    '<p class="hint">核验于 '+esc(r.checked||updated)+' · 默认北京时间，另标地区的日期以当地为准。请预留单位审核时间。</p>'
  $('actions').innerHTML=saveBtn(r)+'<button id="copy" class="secondary">复制链接</button>'+outbound(r.url,'官方指南')
  $('copy').onclick=async()=>{
    const link=urlFor(r.id)
    try{await navigator.clipboard.writeText(link); $('copy').textContent='已复制'}
    catch{let input=$('linkCopy');if(!input){input=document.createElement('input');input.id='linkCopy';input.className='shareURL';input.readOnly=true;$('detailContent').append(input)} input.value=link;input.select()}
  }
  $('detail').showModal()
  $('detail').scrollTop=0
  updateURL(r.id)
}
function reset(){
  fromArticle=false;selected.clear();scope='all';$('q').value='';$('range').value='';render()
}
$('updated').textContent=updated+' 更新'
$('stamp').textContent=updated
for(const name of new Set(rows.flatMap(r=>r.tags)))$('range').add(new Option(name,name))
$('q').value=params.get('q')||''
$('range').value=params.get('field')||''
$('q').oninput=$('range').onchange=()=>{fromArticle=false;render()}
$('reset').onclick=reset
$('all').onclick=()=>{onlySaved=false;reset();window.scrollTo(0,0)}
$('saved').onclick=()=>{onlySaved=true;reset();window.scrollTo(0,0)}
$('top').onclick=()=>window.scrollTo(0,0)
$('close').onclick=()=>$('detail').close()
$('detail').onclose=()=>{active=null;updateURL()}
document.addEventListener('keydown',e=>{if(!specialView&&e.key==='/'&&!active&&document.activeElement!==$('q')){e.preventDefault();$('q').focus()}})
document.addEventListener('click',e=>{
  const button=e.target.closest('button'), data=button?.dataset||{}
  if(data.save) {
    if(saved.has(data.save))saved.delete(data.save);else saved.add(data.save)
    try{localStorage.setItem(key,JSON.stringify([...saved]))}catch{notify('浏览器未允许存储，仅在当前页面保留')}
    if(active)button.outerHTML=saveBtn(active)
    render()
  } else if(data.scope){ fromArticle=false;scope=data.scope;render() }
  else if(data.filter){fromArticle=false;if(selected.has(data.filter))selected.delete(data.filter);else selected.add(data.filter);render()}
  else if(button?.id==='clear'||button?.id==='clearWeek')$('all').click()
  else if(e.target.closest('[data-open]'))detail(rows.find(r=>r.id===e.target.closest('[data-open]').dataset.open))
  else if(e.target===$('detail')){
    const rect=e.target.getBoundingClientRect()
    if(e.clientX<rect.left||e.clientX>rect.right||e.clientY<rect.top||e.clientY>rect.bottom)e.target.close()
  }
})
const specialView = ['calls','news','research','benefits'].includes(params.get('view')) && !!research
if(research){
  $('research-nav').hidden=false
  const view=specialView?params.get('view'):'funds'
  for (const el of document.querySelectorAll('[data-view]')) {
    if(el.dataset.view===view)el.setAttribute('aria-current','page')
  }
}
if(specialView){
  $('grant-list').hidden=true
  $('all').setAttribute('aria-pressed','false')
  $('all').onclick=()=>{location.href='?'}
  $('saved').onclick=()=>{location.href='?saved=1'}
  $('research').hidden=false
  showResearch(params.get('view'))
} else {
  if(params.get('saved')==='1')onlySaved=true
  render()
}
const linked=rows.find(r=>r.id===params.get('id'))
if(linked)detail(linked)
let last=cnTime()
const benefitSignature=()=>visibleBenefits().map(r=>r.id).join('.')
let lastBenefits=benefitSignature()
function refresh(){
  if(specialView){
    // Recheck already-open benefit/news tabs when time advances or the
    // reader returns to them; only re-render if availability actually changes.
    const view=params.get('view'), next=benefitSignature()
    if((view==='benefits'||view==='news')&&next!==lastBenefits){
      lastBenefits=next
      showResearch(view)
    }
    return
  }
  if(last===cnTime())return
  last=cnTime()
  render()
  if(active)detail(active)
}
setInterval(refresh,30000)
document.addEventListener('visibilitychange',refresh)

function visibleBenefits(){
  const t=cnTime(), today=dateOnly(t)
  return (research?.benefits||[]).filter(r=>r.checked===today && (!r.start||r.start<=t) &&
       (!r.end||(r.end.length===10?today<=r.end:t<r.end)))
}

// The URL selects existing public IDs only. All text is placed through DOM nodes.
function showResearch(view) {
  const box=$('research')
  const node=(tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=text;el.className=cls;return el}
  const append=(where,tag,text,cls='')=>{if(text)where.append(node(tag,text,cls))}
  function link(where,url,label,cls='r-cite'){
    if(!url)return
    let u
    try{u=new URL(url)}catch{return}
    if(u.protocol!=='https:'||u.username||u.password)return
    const a=node('a',label+' ↗',cls)
    a.href=u.href;a.target='_blank';a.rel='noopener noreferrer';where.append(a)
  }
  const today=dateOnly(cnTime())
  const want=name=>Array.from(new Set((params.get(name)||'').split('.').filter(v=>/^[a-f0-9]{16}$/.test(v)))).slice(0,6)
  const byKeys=(list,ids)=>ids.map(id=>list.find(r=>r.id===id)).filter(Boolean)
  const open=research.papers.filter(p=>p.end>=today)
  const headers={calls:'期刊征稿',research:'本期征稿与开放基金',news:'科教动态',benefits:'开发者福利'}
  document.title=headers[view]+' · 比赛狗'
  box.replaceChildren(node('h1',headers[view]))
  append(box,'p',research.checked_at.slice(0,16).replace('T',' ')+' 核验 · 北京时间','r-meta')
  if(view==='calls'||view==='research')append(box,'p','截稿按期刊原文日期，时区以投稿系统为准。JCR 分区和影响因子采用 2025 年数据。中科院大类分区为 2025 年历史参考，中文目录等级单列。','r-meta')
  function group(where,heading,data,type,lost=0){
    const h=node('div','','groupHead')
    const title=node('h2',heading);title.append(node('small',String(data.length)+' 条'));h.append(title);where.append(h)
    const block=node('div','','r-sheet')
    for(const r of data){
      const card=node('article','','r-row'),copy=node('div')
      card.append(copy)
      if(type==='calls'){
        append(copy,'p',r.category+'　/　'+r.topic,'r-kicker')
        append(copy,'h3',r.journal)
        append(copy,'p',r.title)
        append(copy,'p',r.scope)
        append(copy,'p',r.rank+(r.cas?'　·　中科院 2025 '+r.cas:''),'r-price')
        append(copy,'p','投稿截止 '+r.end+'　·　'+r.fee,'r-meta')
        link(copy,r.ranking,'分区与目录依据');link(copy,r.cas_ref,'大类分区参考')
        link(card,r.url,'征稿原文','r-open')
      } else if(type==='funds'){
        append(copy,'p',r.host,'r-kicker')
        append(copy,'h3',r.title)
        append(copy,'p',r.money,'r-price')
        append(copy,'p',r.who);append(copy,'p',r.how)
        append(copy,'p',deadline(r),'r-meta')
        link(copy,r.extra,'补充说明');link(card,r.url,'申报指南','r-open')
      } else if(type==='benefits'){
        append(copy,'p',r.category,'r-kicker')
        append(copy,'h3',r.title)
        append(copy,'p',r.amount,'r-price')
        append(copy,'p','资格 · '+r.eligibility)
        append(copy,'p','适用范围 · '+r.region)
        append(copy,'p','领取 · '+r.claim)
        append(copy,'p','有效期 · '+r.validity,'r-meta')
        append(copy,'p','费用风险 · '+r.risk)
        append(copy,'p','官方核验 · '+r.checked,'r-meta')
        link(card,r.url,'官方福利规则','r-open')
      } else{
        append(copy,'p',r.topic+'　/　'+r.published.slice(0,10),'r-kicker')
        append(copy,'h3',r.headline)
        append(copy,'p',r.summary&&!r.reviewed?'原文摘句　「'+r.summary+'」':r.summary)
        append(copy,'p','读者提示　'+r.why)
        append(copy,'p',r.source+'　·　'+r.original,'r-meta')
        link(card,r.url,'消息原文','r-open')
      }
      block.append(card)
    }
    if(data.length)where.append(block)
    if(lost)append(where,'p','本期另有 '+lost+' 条未在当前核验列表中，可从文章中的二维码查原文。','r-meta')
    if(!lost&&!data.length)append(where,'p','暂无符合条件的内容。','r-meta')
  }
  if(view==='research'){
    const ids=want('papers'),calls=byKeys(open,ids)
    const grants=byKeys(rows.filter(r=>['cn','world'].includes(state(r))),picks)
    if(ids.length)group(box,'期刊征稿',calls,'calls',ids.length-calls.length)
    if(picks.length)group(box,'开放基金',grants,'funds',picks.length-grants.length)
    link(box,new URL('?view=calls',location.href).href,'查看全部征稿')
    link(box,new URL('?',location.href).href,'查看基金库')
    return
  }
  // The site may be cached; an old verification day or elapsed deadline
  // is never represented as a currently claimable benefit.
  const currentBenefits=visibleBenefits()
  if(view==='benefits'){
    append(box,'p','仅列当天已核对官方条款、尚在有效期的权益。具体资格、余额与扣费规则须以官方账户为准。','r-meta')
    group(box,'已核验福利',currentBenefits,'benefits')
    return
  }
  if(view==='news'){
    const ids=want('ids'),all=research.news.concat(research.archive||[])
    if(ids.length){
      const items=byKeys(all,ids)
      group(box,'本期原文',items,'news',ids.length-items.length)
    }
    const benefitIds=want('benefits'),selected=byKeys(currentBenefits,benefitIds)
    if(benefitIds.length)group(box,'本期开发者福利',selected,'benefits',benefitIds.length-selected.length)
    const rest=research.news.filter(r=>!ids.includes(r.id))
    if(rest.length||!ids.length)group(box,'近期消息',rest,'news')
    link(box,new URL('?view=benefits',location.href).href,'查看开发者福利')
    return
  }
  const toolbar=node('div','','r-tools'),field=node('input'),select=node('select')
  field.placeholder='搜索期刊、方向或主题';field.setAttribute('aria-label',field.placeholder)
  select.setAttribute('aria-label','按期刊分区或目录筛选')
  for(const label of ['全部分区','JCR Q1','JCR Q2','中文期刊'])select.add(new Option(label,label))
  const target=node('div')
  function search(){
    const q=field.value.trim().toLowerCase()
    const filtered=open.filter(r=>[r.title,r.journal,r.topic,r.scope,r.category,r.rank,r.cas].join(' ').toLowerCase().includes(q)&&
      (select.selectedIndex===0||(select.selectedIndex===3?r.rank.startsWith('CCF'):r.rank.startsWith(select.value))))
    target.replaceChildren()
    group(target,'正在征稿',filtered,'calls')
  }
  toolbar.append(field,select);box.append(toolbar,target)
  field.oninput=select.onchange=search;search()
}
