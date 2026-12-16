'use strict';
const $ = id => document.getElementById(id);
const el = (sel,root=document) => [...root.querySelectorAll(sel)];
const fmt = n=>n.toLocaleString('zh-CN');
const call = (op, body={})=>window.webkit.messageHandlers.desk.postMessage({op,...body});
const icons = {
  frame:'M3 9V5a2 2 0 012-2h4m6 0h4a2 2 0 012 2v4m0 6v4a2 2 0 01-2 2h-4m-6 0H5a2 2 0 01-2-2v-4M7 8h10M7 12h7M7 16h9',
  grid:'M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3ZM14 14h7v7h-7Z',
  search:'M18 10.5a7.5 7.5 0 11-15 0 7.5 7.5 0 0115 0ZM16 16l5 5',
  folder:'M3 6a2 2 0 012-2h4l3 3h7a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2ZM3 10h18',
  out:'M12 3v13m-5-5 5 5 5-5M3 15v4a2 2 0 002 2h14a2 2 0 002-2v-4',
  type:'M5 4h14M5 9h14M5 14h9M5 19h12',
  photo:'M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2Zm-2 13 6-6 6 6 3-3 3 3M17 9a1.5 1.5 0 11-3 0 1.5 1.5 0 013 0Z',
  trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  pause:'M21 12a9 9 0 11-18 0 9 9 0 0118 0ZM10 9v6m4-6v6',
  empty:'M21 12a9 9 0 11-18 0 9 9 0 0118 0Z',
  heart:'M12 21 3 12C-2 5 7 0 12 6c5-6 14-1 9 6Z',
  check:'M20 12a8 8 0 11-8-8m-4 7 4 4 9-10',
  yes:'M4 12l5 5L20 6',
  refresh:'M3 11a9 9 0 0115-6l3 4m0-6v6h-6M21 13a9 9 0 01-15 6l-3-4m0 6v-6h6',
  help:'M21 12a9 9 0 11-18 0 9 9 0 0118 0ZM9.5 9a2.5 2.5 0 115 0c0 2-2.5 2-2.5 4m0 3v.2',
  info:'M21 12a9 9 0 11-18 0 9 9 0 0118 0ZM12 11v5m0-9v.5',
  expand:'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6',
  left:'M15 5l-7 7 7 7', right:'M9 5l7 7-7 7',
  crop:'M6 3v15h15M3 6h15v15M10 14 20 4',
  scan:'M3 8V3h5m8 0h5v5M3 16v5h5m8 0h5v-5M7 9h10M7 12h10M7 15h7',
  order:'M7 4v16m-4-4 4 4 4-4M17 20V4m-4 4 4-4 4 4',
  undo:'M9 5 3 11l6 6M3 11h12a6 6 0 016 6v2',
  close:'M5 5l14 14M19 5 5 19',
  video:'M7 4h8l5 5v11H4V4ZM9 9l6 3-6 4Z',
  mixed:'M3 4h18v16H3ZM7 8h3v4H7ZM14 8h3M14 12h3M7 16h10',
  clock:'M21 12a9 9 0 11-18 0 9 9 0 0118 0ZM12 6v6l4 2'
};
function icon(name){return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[name]+'"/></svg>'}
el('[data-icon]').forEach(n=>n.innerHTML=icon(n.dataset.icon));
const actions = {all:'全部截图',unset:'未选择',text:'提取文案',image:'提取图片',both:'图文都留',later:'暂不处理',trash:'待删除'};
const kindLabel={all:'全部类型',douyin:'疑似抖音',text:'文字较多',image:'图片为主',mixed:'图文混合',unknown:'待识别'};
const symbols={all:'grid',unset:'empty',text:'type',image:'photo',both:'mixed',later:'pause',trash:'trash',douyin:'video',mixed:'mixed',unknown:'clock'};
let data=[],byKey=new Map(),state={},canUndo=false,period='recent',category='all',filter='all',onlyHearts=false;
let newest=true,active=null,visible=[],page=0,multi=false,picked=new Set(),anchor=null,term='',since='',today='';
let saving=false,busy=false,toastTimer=0,lookups=0;
let sameSize='',month='',viewMarks=[];
let products={images:{},texts:{}},finishedView=false,savedCount=0;
const readingArea=k=>state[k]?.action==='text'?state[k]?.crop:state[k]?.textCrop;
const pictureArea=k=>['image','both'].includes(state[k]?.action)?state[k]?.crop:null;
const resultKeys=()=>[...new Set([...Object.keys(products.images),...Object.keys(products.texts)])];
const productLabel=entry=>entry?.kind==='repair'?'修复版':entry?.kind==='text'?'文案':'裁剪版';
function updateHistory(){
  $('history').querySelector('span').textContent='处理记录 · '+fmt(resultKeys().length);
}
$('history').onclick=()=>{
  const keys=resultKeys(), get=k=>products.images[k]||products.texts[k];
  keys.sort((l,r)=>get(r).date.localeCompare(get(l).date));
  const list=document.createDocumentFragment();
  $('savedCount').textContent='标记共 '+fmt(savedCount)+' 条 · '+fmt(keys.length)+' 张已处理 · 文案 '+fmt(Object.keys(products.texts).length)+' 份 · 图片 '+fmt(Object.keys(products.images).length)+' 张';
  for(const key of keys){
    const row=document.createElement('div');row.className='historyItem';
    const detail=document.createElement('div'),label=document.createElement('small');
    detail.textContent=get(key).date+(byKey.has(key)?'':'  ·  本机副本已移出');
    label.textContent=get(key).name;detail.append(label);row.append(detail);
    for(const entry of [products.texts[key],products.images[key]]){
      if(!entry)continue;
      const reveal=document.createElement('button');reveal.textContent='定位'+productLabel(entry);
      reveal.onclick=guard(()=>call('product',{id:key,forText:entry.kind==='text'}));row.append(reveal);
    }
    list.append(row)
  }
  $('savedList').replaceChildren(list);openDialog('historyDialog')
};
$('resultsFolder').onclick=guard(()=>call('results'));
$('compare').onclick=()=>{
  if(active&&products.images[active]){finishedView=!finishedView;showActive()}
};
function updateMonths(){
  const months=new Set(data.filter(a=>period==='all'||recent(a)).map(x=>x.date.slice(0,7)));
  if(!months.has(month))month='';
  $('month').replaceChildren(new Option('所有月份',''),...[...months].map(m=>new Option(m,m)));
  $('month').value=month;
}
const perPage=48;
const actionOf=key=>state[key]?.action||'unset';
const recent=x=>x.date.slice(0,10)>=since && x.date.slice(0,10)<=today;
const matchesCategory=(x,c)=>c==='all'||(c==='douyin'?x.douyin:x.kind===c);
function toast(text){
  $('toast').textContent=text;$('toast').hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,3200)
}
function handleError(error){
  const message=error?.message||String(error);
  if(document.querySelector('dialog[open]')){
    const d=document.querySelector('dialog[open]');
    let box=d.querySelector('.err');
    if(!box){box=document.createElement('p');box.className='err';d.append(box)}
    box.textContent=message
  }else toast(message);
}
function guard(fn){return (...args)=>{try{return Promise.resolve(fn(...args)).catch(handleError)}catch(error){handleError(error)}}}
function openDialog(id){
  const d=$(id);d.querySelector('.err')?.remove();
  if(!d.open)d.showModal()
}
for(const button of el('[data-close]'))button.onclick=()=>$(button.dataset.close).close();
function redrawFilters(container,names,counts,selection,set){
  const fragment=document.createDocumentFragment();
  for(const [key,title] of Object.entries(names)){
    if(key==='unknown'&&!counts[key]&&selection!==key)continue;
    let button=document.createElement('button');
    button.className='rowButton'+(selection===key?' selected':'');
    button.setAttribute('aria-pressed',key===selection);
    button.dataset.key=key;
    button.innerHTML='<i>'+icon(symbols[key])+'</i><span>'+title+'</span><b>'+fmt(counts[key]||0)+'</b>';
    button.onclick=()=>{if(!saving){set(key);newView()}};
    fragment.append(button)
  }
  $(container).replaceChildren(fragment)
}
function compute(){
  const scoped=period==='recent'?data.filter(recent):data;
  const found=scoped.filter(a=>(!month||a.date.startsWith(month))&&(!sameSize||dim(a)===sameSize)&&
    (!term||(a.date+' '+a.file).toLowerCase().includes(term)));
  const hearts=found.reduce((n,x)=>n+Number(x.favorite),0);
  const base=onlyHearts?found.filter(a=>a.favorite):found;
  const set=base.filter(a=>matchesCategory(a,category));
  viewMarks=set.filter(x=>!!state[x.key]);
  const counts={all:set.length}, kinds={all:base.length};
  for(const a of base){
    kinds[a.kind]=(kinds[a.kind]||0)+1;
    if(a.douyin)kinds.douyin=(kinds.douyin||0)+1
  }
  for(const x of set){let action=actionOf(x.key);counts[action]=(counts[action]||0)+1}
  visible=filter==='all'?set:set.filter(x=>actionOf(x.key)===filter);
  if(!newest)visible.reverse();
  el('[data-time]').forEach(n=>{n.classList.toggle('selected',n.dataset.time===period);n.setAttribute('aria-pressed',n.dataset.time===period)});
  $('favorite').classList.toggle('selected',onlyHearts);
  $('favorite').setAttribute('aria-pressed',onlyHearts);
  $('favorite').querySelector('b').textContent=fmt(hearts);
  redrawFilters('states',actions,counts,filter,key=>filter=key);
  redrawFilters('kinds',kindLabel,kinds,category,key=>category=key);
  const n=set.length-(counts.unset||0);
  $('progress').style.width=(n*100/Math.max(1,set.length))+'%';
  $('progressText').textContent='已标记 '+fmt(n)+' / '+fmt(set.length);
  $('title').textContent=actions[filter];
  $('total').textContent=fmt(visible.length)+' 张';
  const parts=[period==='recent'?since.replaceAll('-','.')+' – '+today.replaceAll('-','.'): '全部年份'];
  if(month)parts[0]=month;
  if(sameSize)parts.push(sameSize.replace('x',' × '));
  if(category!=='all')parts.push(kindLabel[category]);
  if(onlyHearts)parts.push('只看红心');
  if(term)parts.push('查找结果');
  $('dates').textContent=parts.join('  /  ');
  $('reset').hidden=!onlyHearts&&!term&&!month&&!sameSize&&filter==='all'&&category==='all';
  $('order').querySelector('span').textContent=newest?'最新在前':'最早在前';
}
function clearMulti(){
  picked.clear();multi=false;anchor=null
}
function newView(keep=null){
  if(saving||busy)return;
  clearMulti();finishedView=false;compute();
  const index=keep?visible.findIndex(a=>a.key===keep):-1;
  active=visible[Math.max(index,0)]?.key||null;
  page=Math.floor(Math.max(index,0)/perPage);
  drawPage();$('roll').scrollTop=0;showActive(true)
}
function reset(all){
  term='';$('search').value='';category='all';filter='all';onlyHearts=false;
  if(all)period='all';month='';sameSize='';updateMonths();newView()
}
function drawPage(){
  const count=Math.ceil(visible.length/perPage);
  page=Math.min(Math.max(0,page),Math.max(0,count-1));
  const subset=visible.slice(page*perPage,(page+1)*perPage);
  const fragment=document.createDocumentFragment();
  subset.forEach(a=>{
    const tile=document.createElement('div');
    tile.className='tile';tile.dataset.key=a.key;tile.tabIndex=0;
    tile.setAttribute('role','button');
    tile.setAttribute('aria-label',a.date+(a.favorite?' 红心收藏':'')+' '+actions[actionOf(a.key)]);
    const label=actionOf(a.key);
    const hint=a.douyin?'疑似抖音':kindLabel[a.kind];
    const crop=pictureArea(a.key)||readingArea(a.key);
    tile.innerHTML='<div class="thumb"><img alt="" loading="lazy"><div class="tick" title="勾选或取消">'+icon('yes')+'</div>'+
      (a.favorite?'<div class="heart" title="图库红心 · 只读">'+icon('heart')+'</div>':'')+
      (label==='unset'?'':'<div class="sticker '+label+'">'+icon(crop?'crop':symbols[label])+actions[label]+'</div>')+
      '</div><div class="tileCaption"><span></span><span class="'+(a.douyin?'dy':'')+'"></span></div>';
    const img=tile.querySelector('img');
    img.onerror=()=>img.parentNode?.classList.add('bad');
    img.src='shots://local/thumb/'+a.key;
    tile.querySelector('.tileCaption span').textContent=a.date.slice(0,10).replaceAll('-','.');
    tile.querySelector('.tileCaption span:last-child').textContent=hint;
    tile.title=a.date+'  ·  '+kindLabel[a.kind]+(a.douyin?'  ·  疑似抖音':'')+(a.edited?'  ·  已编辑':'');
    tile.onclick=e=>{
      if(saving||busy)return;
      if(multi||e.shiftKey||e.metaKey||e.target.closest('.tick'))togglePick(a.key,e.shiftKey);
      else focusItem(a.key)
    };
    tile.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();tile.click()}};
    tile.ondblclick=e=>{if(!multi&&!e.target.closest('.tick'))detail(false)};
    fragment.append(tile)
  });
  $('grid').replaceChildren(fragment);
  $('page').textContent=count?(page+1)+' / '+count+' 页':'0 页';
  $('prevPage').disabled=page<1;
  $('nextPage').disabled=page>=count-1;
  $('noItems').hidden=subset.length>0;
  $('grid').hidden=!subset.length;
  paintSelection()
}
function paintSelection(){
  $('multi').classList.toggle('selected',multi);
  $('multi').querySelector('span').textContent=multi?'结束多选':'多选';
  $('batch').hidden=!multi;
  $('picked').textContent='已勾选 '+fmt(picked.size)+' 张';
  $('grid').classList.toggle('multi',multi);
  for(const tile of $('grid').children){
    const k=tile.dataset.key;
    tile.classList.toggle('active',active===k);
    tile.classList.toggle('picked',picked.has(k));
    tile.setAttribute('aria-pressed',multi?picked.has(k):active===k)
  }
  const noTarget=multi?!picked.size:!active;
  el('#actions button').forEach(b=>{
    b.disabled=noTarget||saving;
    b.classList.toggle('on',!multi&&!!active&&actionOf(active)===b.dataset.action)
  });
  const targets=multi?[...picked]:(active?[active]:[]);
  const protectedOnly=targets.length>0&&targets.every(k=>byKey.get(k)?.favorite);
  const removing=targets.length>0&&targets.every(k=>actionOf(k)==='trash');
  for(const button of el('[data-action=trash]')){
    button.disabled=noTarget||saving||protectedOnly;
    button.title=protectedOnly?'已保护归集时的红心截图':removing?'再按 4 撤销待删':'只标记，自动跳过红心';
  }
  $('unmark').querySelector('b').textContent=removing?'撤销待删':'取消标记';
  $('actions').querySelector('[data-action=trash] b').textContent=removing?'撤销待删':'待删除';
  $('zoomTools').querySelector('[data-action=trash]').textContent=removing?'4 撤销待删':'4 待删除';
  $('trashBar').hidden=filter!=='trash';
  if(filter==='trash'){
    const n=multi?picked.size:visible.length;
    $('trashHint').textContent=multi?'仅核对勾选的 '+fmt(n)+' 张':'当前筛选共 '+fmt(n)+' 张，含其他页';
    $('reviewTrash').disabled=!n||saving||busy;
  }
  $('undo').disabled=!canUndo||saving;
  $('unmark').disabled=noTarget||saving||!(multi?[...picked]:[active]).some(k=>state[k]);
  $('advance').disabled=multi;
  $('crop').disabled=multi?!picked.size:!active;
  $('crop').lastChild.textContent=multi?'批量框选':'框选';
  $('readText').disabled=multi||!active;
  $('mode').textContent=protectedOnly?'红心受保护，导出也不会清理这张截图。':multi?'多选可跨页。图文都留会保留本机截图。':'1 仅文案，导出成功默认清理本机副本。5 图文都留，保留截图。'
}
function showActive(scroll=false){
  const a=byKey.get(active);
  $('held').hidden=!a?.favorite;
  $('shotDate').textContent=a?a.date:'没有选中的截图';
  $('shotSize').textContent=a?a.width+' × '+a.height+'   ·   '+kindLabel[a.kind]+
      (a.edited?'   ·   编辑版':'')+(a.source==='filename'?'   ·   文件名识别':''):'';
  $('shotSize').title=a?.file||'';
  $('sameSize').disabled=!sameSize&&!a;
  $('sameSize').textContent=sameSize?'全部尺寸':'同尺寸';
  $('sameSize').classList.toggle('selected',!!sameSize);
  $('zoom').disabled=$('reveal').disabled=!a;
  $('large').hidden=!a;$('issue').hidden=true;
  $('counter').hidden=!a;
  const i=visible.findIndex(x=>x.key===active);
  $('counter').textContent=fmt(i+1)+' / '+fmt(visible.length);
  $('previous').disabled=i<=0;
  $('next').disabled=i<0||i===visible.length-1;
  if(a){
    const ready=products.images[a.key];
    if(!ready)finishedView=false;
    $('compare').hidden=!ready;
    $('compare').textContent=finishedView?'查看截图':'查看'+productLabel(ready);
    const src='shots://local/preview/'+a.key+(finishedView?'?finished':'');
    if($('large').src!==src){
      $('large').onerror=()=>{$('issue').hidden=false;$('large').hidden=true};
      $('large').src=src
    }
  }else {$('large').removeAttribute('src');$('compare').hidden=true}
  const hasCut=pictureArea(active)||readingArea(active);
  $('currentMark').textContent=a?actions[actionOf(active)]+(hasCut?' · 已框选':products.images[active]?' · 已出图':''):'';
  $('currentMark').dataset.value=actionOf(active);
  paintSelection();
  if(scroll)$('grid').querySelector('.active')?.scrollIntoView({block:'nearest',inline:'nearest'})
}
function focusItem(key,scroll=true){
  if(!key||saving)return;
  const i=visible.findIndex(x=>x.key===key);if(i===-1)return;
  if(active!==key)finishedView=false;
  active=key;
  const next=Math.floor(i/perPage);
  if(page!==next){page=next;drawPage();$('roll').scrollTop=0}
  showActive(scroll)
}
function move(n){
  const i=visible.findIndex(x=>x.key===active);
  if(i>=0)focusItem(visible[i+n]?.key)
}
function togglePick(key,range=false){
  if(saving||!key)return;
  multi=true;
  const i=visible.findIndex(a=>a.key===key), j=visible.findIndex(a=>a.key===anchor);
  if(range&&i>=0&&j>=0){
    for(let t=Math.min(i,j);t<=Math.max(i,j);t++)picked.add(visible[t].key)
  }else if(picked.has(key))picked.delete(key);else picked.add(key);
  anchor=key;focusItem(key,false)
}
function applyDelta(reply){
  for(const [key,value] of Object.entries(reply.delta)){if(value)state[key]=value;else delete state[key]}
  canUndo=reply.canUndo;savedCount=reply.savedCount;
}
async function mark(action,options={}){
  if(saving||busy)return;
  let ids=options.ids|| (multi?[...picked]:active?[active]:[]);
  if(!ids.length){toast('请先点选截图');return}
  let protectedCount=0;
  if(action==='trash'){
    const allowed=ids.filter(k=>byKey.get(k)&&!byKey.get(k).favorite);
    protectedCount=ids.length-allowed.length;
    if(!allowed.length){toast('红心收藏已保护，未加入待删');return}
    ids=allowed;
    if(ids.every(k=>actionOf(k)==='trash'))action=null;
  }
  const untrash=!action&&ids.every(k=>actionOf(k)==='trash');
  const selected=new Set(ids),start=visible.findIndex(x=>x.key===active);
  const next=visible.slice(start+1).find(x=>!selected.has(x.key))?.key;
  const advance=options.advance??($('advance').checked&&!multi&&!!action);
  const previous=active;
  saving=true;$('stored').textContent='保存中…';
  try {
    const reply=await call('mark',{ids,action,crop:options.crop||null,reset:!!options.reset,forText:!!options.forText});
    applyDelta(reply);
    clearMulti();compute();
    const allowed=new Set(visible.map(x=>x.key));
    active=(advance&&allowed.has(next)?next:null)||(allowed.has(previous)?previous:null)||
       visible[Math.max(0,Math.min(start,visible.length-1))]?.key||null;
    finishedView=false;
    page=Math.max(0,Math.floor(visible.findIndex(x=>x.key===active)/perPage));
    saving=false;
    drawPage();showActive(true);
    $('stored').textContent='标记 '+fmt(savedCount)+' · 已保存';
    if(action==='trash'||untrash||protectedCount||ids.length>1||!visible.length){
      const verb=untrash?'已撤销待删':action?'已标为「'+actions[action]+'」':'已取消标记';
      toast(verb+' · '+ids.length+' 张'+(protectedCount?'，跳过 '+protectedCount+' 张红心':''))
    }
  } catch(error){$('stored').textContent='未保存，请重试';throw error}
  finally{saving=false;paintSelection()}
}
async function undo(){
  if(!canUndo||saving||busy)return;
  saving=true;
  try {
    const reply=await call('undo');applyDelta(reply);
    const first=reply.ids[0];
    if(first&&!visible.some(a=>a.key===first)){
      filter='all';category='all';onlyHearts=false;term='';$('search').value='';
      if(!recent(byKey.get(first)))period='all';month='';sameSize='';updateMonths()
    }
    saving=false;newView(first);
    $('stored').textContent='标记 '+fmt(savedCount)+' · 已保存';
    toast('已撤销上次标记，共 '+reply.ids.length+' 张')
  } finally{saving=false}
}
async function load(){
  if(saving||busy)return;busy=true;
  $('starting').hidden=false;$('starting').querySelector('h1').textContent='正在读取本机清单';
  $('starting').querySelector('p').textContent='';$('retry').hidden=true;
  try {
    const reply=await call('load');
    data=reply.cards;byKey=new Map(data.map(a=>[a.key,a]));state=reply.state;canUndo=reply.canUndo;
    products=reply.products;savedCount=reply.savedCount;updateHistory();
    since=reply.since;today=reply.today;updateMonths();
    $('nAll').textContent=fmt(data.length);$('nRecent').textContent=fmt(data.filter(recent).length);
    $('stored').textContent='标记 '+fmt(savedCount)+' · 红心保护';
    busy=false;
    if(!active&&data.some(a=>recent(a)&&state[a.key])&&data.some(a=>recent(a)&&!state[a.key]))filter='unset';
    newView(active);
    $('starting').hidden=true;
    document.body.dataset.ready='yes'
  }catch(error){
    $('starting').querySelector('h1').textContent='暂时无法读取截图清单';
    $('starting').querySelector('p').textContent=error?.message||String(error);
    $('retry').hidden=false;
  }finally{busy=false}
}
let cut=null,cutMode=false,position=null,ratio=1,detailItem=null,cutItems=[],cutIndex=0;
const lastRects=new Map();
const dim=a=>a.width+'x'+a.height;
function showDetailItem(){
  detailItem=byKey.get(cutItems[cutIndex]);
  $('detailTitle').textContent=(cutMode?'框选内容':'放大查看')+'  ·  '+(cutItems.length>1?((cutIndex+1)+' / '+cutItems.length+' 张'):detailItem.date);
  const processed=finishedView&&!cutMode&&!!products.images[detailItem.key];
  $('fullImage').onload=()=>{
    if(processed&&detailItem&&$('detail').open){
      detailItem={...detailItem,width:$('fullImage').naturalWidth,height:$('fullImage').naturalHeight};
      setRatio(fitRatio(),false)
    }
  };
  $('fullImage').src='shots://local/full/'+detailItem.key+(processed?'?finished':'');
}
$('cutNext').onclick=()=>{cutIndex=(cutIndex+1)%cutItems.length;showDetailItem()};
$('repeatCut').onclick=()=>{cut=lastRects.get(dim(detailItem));drawCut()};
$('uncrop').onclick=guard(async()=>{
  const key=detailItem.key,forText=actionOf(key)==='text'||(actionOf(key)==='both'&&!pictureArea(key));
  $('detail').close();await mark(actionOf(key),{ids:[key],reset:true,advance:false,forText});toast(forText?'已取消文字选框':'已取消图片选框')
});
function fitRatio(item=detailItem){
  const wrap=$('canvasWrap');
  return Math.min((wrap.clientWidth-20)/item.width,(wrap.clientHeight-20)/item.height,1)
}
function setRatio(scale,center=true){
  if(!detailItem)return;
  const board=$('board'),wrap=$('canvasWrap');
  const base=fitRatio();
  const cx=board.offsetWidth>wrap.clientWidth?(wrap.scrollLeft+wrap.clientWidth/2)/board.offsetWidth:.5;
  const cy=board.offsetHeight>wrap.clientHeight?(wrap.scrollTop+wrap.clientHeight/2)/board.offsetHeight:.5;
  ratio=Math.min(6,Math.max(base,scale));
  board.style.width=Math.max(1,Math.round(detailItem.width*ratio))+'px';
  board.style.height=Math.max(1,Math.round(detailItem.height*ratio))+'px';
  $('scale').textContent=(ratio*100).toFixed(ratio<.1?1:0)+'%';
  $('minus').disabled=ratio<=base+.00001;
  $('plus').disabled=ratio>=6;
  if(center){
    wrap.scrollLeft=Math.min(1,cx)*board.offsetWidth-wrap.clientWidth/2;
    wrap.scrollTop=Math.min(1,cy)*board.offsetHeight-wrap.clientHeight/2;
  }else{wrap.scrollLeft=0;wrap.scrollTop=0}
}
function drawCut(){
  const frame=$('frame');
  frame.hidden=!cutMode||!cut;
  const w=cut?Math.round((cut.x+cut.w)*detailItem.width)-Math.round(cut.x*detailItem.width):0;
  const h=cut?Math.round((cut.y+cut.h)*detailItem.height)-Math.round(cut.y*detailItem.height):0;
  $('applyImage').disabled=$('applyText').disabled=!cut||w<2||h<2;
  $('clearCut').disabled=!cut;
  if(frame.hidden)return;
  Object.assign(frame.style,{left:cut.x*100+'%',top:cut.y*100+'%',width:cut.w*100+'%',height:cut.h*100+'%'});
  $('cutSize').textContent=w+' × '+h
}
function detail(cutting){
  if(!active||busy||saving)return;
  cutMode=!!cutting;
  cutItems=cutMode&&multi?[...picked]:[active];
  if(!cutItems.length){toast('先勾选需要框选的截图');return}
  if(cutMode&&new Set(cutItems.map(k=>dim(byKey.get(k)))).size!==1){
    toast('这批尺寸不一致。请只选同尺寸截图，或逐张框选。');return
  }
  cutIndex=Math.max(0,cutItems.indexOf(active));
  showDetailItem();
  const batch=cutItems.length>1;
  cut=batch?null:(pictureArea(detailItem.key)||readingArea(detailItem.key)||null);position=null;
  $('keepBoth').checked=cutItems.some(k=>actionOf(k)==='both');
  $('uncrop').textContent=pictureArea(detailItem.key)?'清除图片框':'清除文字框';
  $('cutNext').hidden=!batch;
  $('repeatCut').hidden=!lastRects.has(dim(detailItem));
  $('uncrop').hidden=batch||!cut;
  $('cutHelp').textContent=batch?'同一选框将应用到全部 '+cutItems.length+' 张。可换张检查。':'拖出选框，拖动四角微调。只保留框内可见像素。';
  $('applyText').textContent=batch?'取文字 · '+cutItems.length+' 张':'框内文字';
  $('applyImage').textContent=batch?'取图片 · '+cutItems.length+' 张':'框内图片';
  $('cropTools').hidden=!cutMode;$('zoomTools').hidden=cutMode;
  $('startCrop').disabled=multi;
  $('board').classList.toggle('cutting',cutMode);
  openDialog('detail');drawCut();
  if(cutMode && detailItem.height > detailItem.width*4){
    setRatio(Math.min(1,($('canvasWrap').clientWidth-40)/detailItem.width),false)
  }else setRatio(fitRatio(),false)
}
$('fullImage').onerror=()=>{if($('detail').open)handleError('无法读取原尺寸副本，请先在访达中核对。')};
$('detail').onclose=()=>{position=null;$('fullImage').removeAttribute('src');detailItem=null};
$('board').ondblclick=()=>{if(!cutMode)setRatio(Math.abs(ratio-1)<.001?fitRatio():1)};
$('fit').onclick=()=>setRatio(fitRatio(),false);
$('plus').onclick=()=>setRatio(ratio*1.5);
$('minus').onclick=()=>setRatio(ratio/1.5);
$('startCrop').onclick=()=>detail(true);
$('clearCut').onclick=()=>{cut=null;drawCut()};
$('zoom').onclick=() => detail(false);
$('large').onclick=()=>detail(false);
$('crop').onclick=()=>detail(true);
const clamp=v=>Math.max(0,Math.min(1,v));
function point(event){
  const rect=$('board').getBoundingClientRect();
  return {x:clamp((event.clientX-rect.left)/rect.width),y:clamp((event.clientY-rect.top)/rect.height)}
}
$('board').onpointerdown=e=>{
  if(!cutMode||e.button!==0)return;
  e.preventDefault();const here=point(e);
  const corner=e.target.dataset.corner;
  const move=cut&&e.target.closest('#frame')&&!corner;
  let from=here;
  if(corner&&cut)from={x:cut.x+(corner.endsWith('w')?cut.w:0),y:cut.y+(corner.startsWith('n')?cut.h:0)};
  position={from,move,base:cut,pointer:e.pointerId};
  $('board').setPointerCapture(e.pointerId);
  if(!move&&!corner){cut=null;drawCut()}
};
$('board').onpointermove=e=>{
  if(!position||position.pointer!==e.pointerId)return;
  const to=point(e), {from,base,move}=position;
  if(move){
    cut={...base,x:Math.min(1-base.w,clamp(base.x+to.x-from.x)),y:Math.min(1-base.h,clamp(base.y+to.y-from.y))}
  }else{
    cut={x:Math.min(from.x,to.x),y:Math.min(from.y,to.y),w:Math.abs(from.x-to.x),h:Math.abs(from.y-to.y)}
  }
  drawCut()
};
$('board').onpointerup=$('board').onpointercancel=()=>{position=null};
for(const [name,action] of [['applyImage','image'],['applyText','text']]){
  $(name).onclick=guard(async()=>{
    if(!cut||!detailItem)return;
    const area={...cut},ids=[...cutItems],dual=$('keepBoth').checked;
    lastRects.set(dim(detailItem),area);
    $('detail').close();
    await mark(dual?'both':action,{ids,crop:area,forText:action==='text'});
    toast((dual?'图文都留 · ':'')+(action==='text'?'已框选文字':'已框选图片'))
  })
}
$('readText').onclick=guard(async()=>{
  if(multi||!active)return;
  const key=active, serial=++lookups;
  const rect=readingArea(key)||null;
  $('textValue').value='正在本机识别，首次载入可能需要半分钟…';$('useBoth').disabled=$('useText').disabled=$('copy').disabled=true;
  $('textHint').textContent=rect?'正在识别框选区域':'正在识别整张截图';
  openDialog('textDialog');
  const t=await call('ocr',{id:key,crop:rect});
  if(serial!==lookups||!$('textDialog').open)return;
  $('textValue').value=t||'未能识别出文字。请尝试框选文字区域。';
  $('copy').disabled=!t;$('useBoth').disabled=$('useText').disabled=false;
  $('textHint').textContent=(rect?'框内文字':'整张截图')+' · 识别结果仅供核对'
});
$('textDialog').onclose=()=>{$('textValue').value='';lookups++};
$('copy').onclick=guard(async()=>{
  if(await call('copy',{text:$('textValue').value}))$('textHint').textContent='已复制到剪贴板'
});
for(const [id,action] of [['useText','text'],['useBoth','both']]){
  $(id).onclick=guard(async()=>{
    $('textDialog').close();await mark(action,{crop:readingArea(active)||null,forText:true})
  })
}
// Freeze the reviewed set. Changing a date or a page must never expand it.
let trashScope=[];
function updateTrashCount(){
  $('trashCount').textContent=fmt(trashScope.length)+' 张待删除 · 点击「撤选」可恢复之前的分类';
  $('moveTrash').disabled=!trashScope.length||busy||saving;
  $('moveTrash').textContent='移到废纸篓（'+fmt(trashScope.length)+'）…'
}
$('reviewTrash').onclick=()=>{
  if(filter!=='trash'||busy||saving)return;
  trashScope=visible.filter(a=>(!multi||picked.has(a.key))&&actionOf(a.key)==='trash'&&!a.favorite);
  if(!trashScope.length){toast('当前没有可处理的待删项');return}
  const list=document.createDocumentFragment();
  for(const item of trashScope){
    const row=document.createElement('div');row.className='trashItem';
    const picture=document.createElement('img');picture.loading='lazy';picture.alt='预览';
    picture.src='shots://local/thumb/'+item.key;
    const detail=document.createElement('div'),name=document.createElement('small');
    detail.textContent=item.date+'  ·  '+item.width+' × '+item.height;
    name.textContent=item.file;detail.append(name);
    const remove=document.createElement('button');remove.textContent='撤选';
    remove.onclick=guard(async()=>{
      if(busy||saving)return;
      await mark(null,{ids:[item.key],advance:false});
      trashScope=trashScope.filter(a=>a.key!==item.key);
      row.remove();updateTrashCount();
      if(!trashScope.length)$('trashDialog').close()
    });
    row.append(picture,detail,remove);list.append(row)
  }
  $('trashList').replaceChildren(list);updateTrashCount();openDialog('trashDialog');$('trashList').scrollTop=0
};
$('trashDialog').oncancel=e=>{if(busy||saving)e.preventDefault()};
$('trashDialog').onclose=()=>{trashScope=[];$('trashList').replaceChildren()};
$('moveTrash').onclick=guard(async()=>{
  if(!trashScope.length||busy||saving)return;
  const ids=trashScope.map(a=>a.key);
  busy=true;
  el('#trashDialog button').forEach(b=>b.disabled=true);
  $('moveTrash').textContent='等待确认和核验…';
  let result;
  try{
    result=await call('trash',{ids})
  }finally{
    busy=false;
    el('#trashDialog button').forEach(b=>b.disabled=false);
    updateTrashCount()
  }
  if(result.cancelled)return;
  $('trashDialog').close();
  await load();
  const note=result.saved?'':'标记保存失败，请核对文件夹。';
  toast('已将 '+result.moved+' 张本机副本移到废纸篓。'+(result.failed?result.failed+' 张未移动，保留待删。':'')+note)
});
let exportScope=[];
function needsOutput(item){
  const key=item.key, mark=state[key];
  if(!mark)return false;
  const matches=(product,area)=>!!product&&product.sourceSHA===mark.sha&&
    ['x','y','w','h'].every(axis=>product.area?.[axis]===area?.[axis]);
  const textReady=matches(products.texts[key],readingArea(key));
  const imageReady=matches(products.images[key],pictureArea(key));
  return (['text','both'].includes(mark.action)&&!textReady)||
         (['image','both'].includes(mark.action)&&!imageReady)
}
function inScope(){
  return filter==='unset'||filter==='all'?viewMarks:visible
}
function stats(){
  const scope=$('scope').value;
  exportScope=scope==='new'?inScope().filter(needsOutput):scope==='all'?data:
    scope==='marked'?viewMarks:scope==='chosen'?visible.filter(x=>picked.has(x.key)):visible;
  const n=exportScope.length,counts={text:0,image:0,both:0,later:0,trash:0,unset:0};
  let pending=0,cleanable=0;
  for(const a of exportScope){
    const m=actionOf(a.key);counts[m]++;
    if(m==='text'&&!a.favorite)cleanable++;
    const prepared=products.images[a.key];
    if(['image','both'].includes(m)&&!pictureArea(a.key)&&(!prepared||prepared.area))pending++
  }
  $('exportStats').innerHTML=['text','image','both','later','trash'].map(k=>'<div><small>'+actions[k]+'</small><b>'+fmt(counts[k])+'</b></div>').join('');
  $('cleanupOption').hidden=!cleanable;
  const clean=!!cleanable&&$('cleanup').checked;
  $('cleanupNote').textContent=clean?'本次最多清理 '+fmt(cleanable)+' 张。保存的文案会逐份回读核验。红心和图文都留始终保留，iCloud 原件不动。':'本次保留全部本机截图，iCloud 原件不动。';
  $('exportNote').textContent=scope==='new'&&!n?'当前没有新增提取项。可切换范围重新导出，或在「处理记录」里查看成品。':'共 '+fmt(n)+' 张。'+(pending?fmt(pending)+' 张待修复，将生成本机清单。':'')+'待删除、暂不处理、未选择均不执行。';
  $('run').textContent=clean?'提取并清理…':'开始提取';
  $('run').disabled=counts.text+counts.image+counts.both===0;
  $('csv').disabled=n===0
}
$('scope').onchange=stats;$('cleanup').onchange=stats;
$('export').onclick=()=>{
  if(saving||busy)return;
  $('options').hidden=false;$('exportBusy').hidden=true;$('exportDone').hidden=true;
  $('csv').hidden=$('run').hidden=$('exportClose').hidden=false;
  $('showResult').hidden=$('copyRequest').hidden=$('stop').hidden=true;
  $('copyRequest').textContent='复制修复指令';
  $('cleanup').checked=true;
  $('scope').querySelector('[value=chosen]').disabled=!picked.size;
  const canExtract=inScope().some(a=>['text','image','both'].includes(actionOf(a.key)));
  $('scope').value=picked.size?'chosen':canExtract?'new':'view';
  stats();openDialog('exportDialog')
};
$('exportDialog').oncancel=e=>{if(busy)e.preventDefault()};
window.onProgress=(done,total)=>{
  $('exportLabel').textContent='正在处理 '+fmt(done)+' / '+fmt(total);
  $('exportProgress').value=done/Math.max(total,1)
};
async function runExport(listOnly){
  if(busy)return;
  busy=true;
  $('options').hidden=$('csv').hidden=$('run').hidden=$('exportClose').hidden=true;
  $('exportBusy').hidden=$('stop').hidden=false;$('stop').disabled=false;
  window.onProgress(0,exportScope.length);
  try{
    const r=await call('export',{ids:exportScope.map(x=>x.key),cleanup:!listOnly&&$('cleanup').checked,listOnly});
    if(r.declined){$('options').hidden=$('run').hidden=$('csv').hidden=false;return}
    const headline=r.cancelled?'导出已停止，已生成的文件保留':listOnly?'已保存分拣清单':'已导出 '+fmt(r.texts)+' 份文案、'+fmt(r.images)+' 张图片';
    $('exportDone').innerHTML='<h1></h1><p></p><p></p>';
    $('exportDone').querySelector('h1').textContent=headline;
    const issues=[r.moved?'本机副本已移到废纸篓 '+r.moved+' 张':'',r.blank?'无正文，保留 '+r.blank+' 张':'',r.unframed?'已列入待修复 '+r.unframed+' 张':'',r.failed?'需核对 '+r.failed+' 张':'',r.moveFailed?'清理未完成 '+r.moveFailed+' 张':'',r.warning].filter(Boolean);
    $('exportDone').querySelector('p').textContent=issues.length?issues.join(' · ')+'。详情见分拣清单。':'每张的处理情况写在「分拣清单.csv」。';
    $('exportDone').querySelector('p:last-child').textContent='图片 / 截图整理 / 提取结果 / '+r.directory;
    $('exportDone').hidden=$('showResult').hidden=false;
    $('copyRequest').hidden=!r.unframed;
    if(r.unframed)$('exportDone').querySelector('p').textContent+=' 点「复制修复指令」发给 Codex 即可处理，不会自动上传。';
    if(!listOnly){busy=false;await load()}
  }finally{
    busy=false;$('exportBusy').hidden=$('stop').hidden=true;$('exportClose').hidden=false
  }
}
$('stop').onclick=guard(async()=>{$('stop').disabled=true;await call('stop')});
$('run').onclick=guard(()=>runExport(false));$('csv').onclick=guard(()=>runExport(true));
$('copyRequest').onclick=guard(async()=>{
  if(await call('copyRequest'))$('copyRequest').textContent='已复制，请发给 Codex'
});
$('showResult').onclick=guard(()=>call('output'));
$('open').onclick=guard(()=>call('show'));
$('reveal').onclick=guard(()=>call(finishedView?'product':'reveal',{id:active}));
$('retry').onclick=$('sync').onclick=load;
$('help').onclick=()=>openDialog('guide');
$('reset').onclick=()=>reset(false);$('showAll').onclick=()=>reset(true);
$('search').oninput=()=>{if(!saving){term=$('search').value.trim().toLowerCase();newView()}};
el('[data-time]').forEach(b=>b.onclick=()=>{if(!saving){period=b.dataset.time;updateMonths();newView()}});
$('month').onchange=()=>{month=$('month').value;$('month').blur();newView()};
$('sameSize').onclick=()=>{if(!saving){sameSize=sameSize?'':dim(byKey.get(active));newView(active)}};
$('favorite').onclick=()=>{if(!saving){onlyHearts=!onlyHearts;newView()}};
$('order').onclick=()=>{if(!saving){newest=!newest;newView()}};
$('prevPage').onclick=()=>focusItem(visible[(page-1)*perPage]?.key);
$('nextPage').onclick=()=>focusItem(visible[(page+1)*perPage]?.key);
$('previous').onclick=()=>move(-1);$('next').onclick=()=>move(1);
$('density').oninput=()=>document.documentElement.style.setProperty('--tile',$('density').value+'px');
$('multi').onclick=()=>{if(multi)clearMulti();else multi=true;paintSelection()};
$('clearPicked').onclick=()=>{picked.clear();anchor=null;paintSelection()};
$('selectPage').onclick=()=>{visible.slice(page*perPage,(page+1)*perPage).forEach(a=>picked.add(a.key));paintSelection()};
$('undo').onclick=guard(undo);
$('unmark').onclick=guard(()=>mark(null,{advance:false}));
for(const b of el('[data-action]'))b.onclick=guard(()=>{
  if($('detail').open)$('detail').close();
  return mark(b.dataset.action)
});
document.addEventListener('keydown',guard(async e=>{
  if(e.isComposing||e.repeat||saving||busy)return;
  if(/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)&&e.target.type!=='checkbox')return;
  const modal=document.querySelector('dialog[open]');
  if(modal&&(modal.id!=='detail'||cutMode))return;
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'&&!modal){e.preventDefault();await undo();return}
  if(e.metaKey||e.altKey||e.ctrlKey)return;
  if(['0','1','2','3','4','5'].includes(e.key)){
    if(e.key==='4'&&(!multi||picked.size)&&(multi?[...picked]:[active]).every(k=>byKey.get(k)?.favorite)){toast('红心收藏已保护');return}
    e.preventDefault();
    if(modal)modal.close();
    await mark([null,'text','image','later','trash','both'][Number(e.key)]);return
  }
  if(e.key===' '){
    e.preventDefault();if(modal)modal.close();else if(active)detail(false);return
  }
  if(!modal){
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();move(e.key==='ArrowLeft'?-1:1)}
    if(e.key==='Escape'&&multi){clearMulti();paintSelection()}
    if(e.key==='?')openDialog('guide')
  }
}));
load();
