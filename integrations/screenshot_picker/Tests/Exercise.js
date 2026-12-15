const assertUI = (condition, why)=>{if(!condition)throw Error(why)};
const until = async (condition, why, attempts=150)=>{
  for(let i=0;i<attempts;i++){
    if(condition())return;
    await new Promise(done=>setTimeout(done,45))
  }
  throw Error('Timeout · '+why+': '+document.querySelector('#toast').textContent)
};
const btn=(selector)=>{const b=document.querySelector(selector);assertUI(b&&!b.disabled,'Missing '+selector);b.click()};
const keyboard=async (key)=>{document.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true}));await until(()=>!saving,'finish key')};
const press=(selector)=>document.querySelector(selector).dispatchEvent(new MouseEvent('click',{bubbles:true}));
assertUI(data.length===62&&visible.length===60,'date window');
await until(()=>$('large').naturalWidth&&el('.thumb img').some(img=>img.naturalWidth>0),'local image delivery');
assertUI(!document.querySelector('img[src^="http"]'),'offline');
btn('#sameSize');assertUI(visible.length===59,'same-size narrowing');btn('#sameSize');
$('month').value=data[0].date.slice(0,7);$('month').dispatchEvent(new Event('change'));
assertUI(visible.length>0&&visible.every(x=>x.date.slice(0,7)===$('month').value),'month narrowing');
btn('#reset');
btn('#favorite');assertUI(visible.length===9&&visible.every(x=>x.favorite),'red heart filter');
btn('#favorite');btn('[data-time=all]');assertUI(visible.length===62,'all years');
btn('[data-time=recent]');btn('#kinds [data-key=douyin]');assertUI(visible.every(x=>x.douyin)&&visible.length===12,'video clues');
btn('#reset');btn('#states [data-key=unset]');
const k=data.map(a=>a.key);
await keyboard('1');assertUI(actionOf(k[0])==='text'&&active===k[1],'mark text then advance');
btn('#export');assertUI($('scope').value==='marked'&&exportScope.length===1,'unfinished filter can export selected items');btn('#exportClose');
await keyboard('2');assertUI(actionOf(k[1])==='image'&&active===k[2],'mark image');
await keyboard('3');assertUI(actionOf(k[2])==='later'&&visible.length===57,'later is different from unseen');
await undo();assertUI(actionOf(k[2])==='unset','undo');
btn('#states [data-key=all]');
btn('#multi');press('.tile[data-key="'+k[2]+'"]');press('.tile[data-key="'+k[3]+'"]');
assertUI(picked.size===2,'pick two');btn('#crop');
assertUI($('detail').open&&cutItems.length===2,'batch crop open');
await until(()=>$('fullImage').naturalWidth>0,'full screenshot');
btn('#cutNext');assertUI(cutIndex===0,'cycle preview');
let b=$('board').getBoundingClientRect();
for(const [type,x,y]of [['pointerdown',.1,.2],['pointermove',.8,.65],['pointerup',.8,.65]]){
  $('board').dispatchEvent(new PointerEvent(type,{bubbles:true,clientX:b.left+x*b.width,clientY:b.top+y*b.height,pointerId:1,button:0}));
}
assertUI(cut&&Math.abs(cut.w-.7)<.01&&Math.abs(cut.h-.45)<.01,'draw rectangle');
btn('#applyImage');
await until(()=>!saving&&!!state[k[2]]?.crop,'apply crop');
assertUI(state[k[3]].crop.w===state[k[2]].crop.w,'batch rectangle');
btn('#multi');press('.tile[data-key="'+k[4]+'"]');press('.tile[data-key="'+k[6]+'"]');btn('#crop');
assertUI(!$('detail').open,'reject mixed size');btn('#clearPicked');btn('#multi');
focusItem(k[4]);await keyboard('3');
btn('#nextPage');assertUI(page===1,'pagination');btn('#prevPage');
press('.tile[data-key="'+k[5]+'"] .tick');
assertUI(picked.size===1&&multi,'quick check');
document.querySelector('.tile[data-key="'+k[8]+'"]').dispatchEvent(new MouseEvent('click',{shiftKey:true,bubbles:true}));
assertUI(picked.size===4,'shift range');
await mark('later');assertUI(state[k[8]].action==='later','mark range');await undo();
await load();assertUI(state[k[3]].crop&&state[k[1]].action==='image','persisted on reload');
btn('#states [data-key=image]');assertUI(visible.length===3,'image queue');
btn('#export');assertUI($('whole').checked===false&&!$('wholeOption').hidden,'no unframed export by default');
btn('#run');await until(()=>!$('exportDone').hidden,'actual export');assertUI($('exportDone').innerText.includes('2 张图片'),'result');
btn('#exportClose');btn('#states [data-key=all]');focusItem(k[0]);
btn('#readText');await until(()=>!$('copy').disabled,'OCR',1500);
assertUI($('textValue').value.includes('文案'),'Chinese text preview');
btn('[data-close=textDialog]');focusItem(k[0]);btn('#crop');btn('#repeatCut');assertUI(!!cut,'reuse crop');
btn('[data-close=detail]');
await until(()=>!$('detail').open,'close crop');
await new Promise(done=>setTimeout(done,120));
assertUI(data.filter(x=>x.favorite).length===9,'heart flags unchanged');
return 'PASS — WebKit filters, keyboard triage, thumbnail range selection, group crop, OCR, export, save and undo';
