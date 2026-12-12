"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
require("../extension/cleanup/rules.js");
require("../extension/cleanup/scanner.js");
require("../extension/cleanup/controller.js");

const AD = "1".repeat(40), MAIN="2".repeat(40);
const rootId="1000000000000000001";
const dir=(id,parentId,name)=>({id,parentId,name,isDir:true,sha1:"",size:"0"});
const file=(id,parentId,sha1,name)=>({id,parentId,sha1,name,isDir:false,size:"1048"});
async function setup() {
  let now=1800000000000;
  const db = {};
  const storage={
    get:async()=>structuredClone(db),
    set:async(o)=>Object.assign(db,structuredClone(o)),
  };
  const records = new Map();
  function add(...items) {for(const it of items)records.set(it.id,it);}
  add(dir("0",null,"根目录"),dir(rootId,"0","云下载"),
      dir("11",rootId,"新下载"),file("12","11",MAIN,"01.jpg"),file("13","11",AD,"02.jpg"),
      dir("14","11","宣传"),file("15","14",AD,"短片.mp4"),
      dir("16","11","混合"),file("17","16",AD,"介绍.jpg"),file("18","16",MAIN,"正片.mp4"));
  const calls=[];
  const pages=[[]];
  const api={
    taskPage:async p=>({tasks:structuredClone(pages[p-1]),pageCount:pages.length}),
    listPage:async(id,offset,limit)=>{
      const path=[];
      let folder=records.get(id);
      if(!folder?.isDir) throw new Error("missing");
      while(folder) {
        path.unshift({id:folder.id,name:folder.name});
        folder=records.get(folder.parentId);
      }
      const items=[...records.values()].filter(r=>r.parentId===id);
      return structuredClone({path,total:items.length,items:items.slice(offset,offset+limit)});
    },
    mkdir:async(p,n)=>{
      const id=String(1000+records.size);
      calls.push(["mkdir",p,n]);add(dir(id,p,n));return id;
    },
    move:async(id,p)=>{
      assert.equal(db.cleanup.journal.plan.id,id,"moves must be journaled first");
      calls.push(["move",id,p]);
      records.get(id).parentId=p;
    },
  };
  const start=()=>CleanupController.create({storage,api,rootId,index:new Set([AD+":1048"]),clock:()=>now});
  const svc=await start();
  const mode=mode=>svc.dispatch({type:"mode",mode});
  const run=()=>svc.dispatch({type:"alarm"});
  function finish(changes={},page=0) {
    now+=2000;
    pages[page]??=[];
    pages[page].push({id:"11",isDir:true,addedAt:now,parentId:rootId,status:2,...changes});
  }
  return {db,storage,svc,api,records,add,calls,mode,run,finish,start,pages};
}
test("off and preview never create or move, switching to auto excludes existing tasks",async()=>{
  const t=await setup();
  t.finish();
  assert.equal((await t.run()).mode,"off");
  await assert.rejects(t.mode("auto"));
  await t.mode("preview");
  assert.equal((await t.run()).events.length,0);
  t.finish({},1);
  assert.equal((await t.run()).events.filter(e=>e.kind==="preview").length,3);
  await t.mode("auto");
  await t.run();
  assert.deepEqual(t.calls,[]);
});
test("auto isolates exact matches in mixed contents and keeps task root, then restores by ID after rename",async()=>{
  const t=await setup();
  await t.mode("preview");await t.mode("auto");t.finish();
  t.records.get("11").name="改名插件重命名";
  const s=await t.run();
  assert.equal(s.error,"");
  assert.equal(s.events.filter(e=>e.canUndo).length,3);
  assert.deepEqual(t.calls.filter(c=>c[0]==="move").map(c=>c[1]),["13","14","17"]);
  assert.equal(t.records.get("12").parentId,"11");
  assert.equal(t.records.get("18").parentId,"16");
  assert.equal(t.records.get("11").name,"改名插件重命名");
  await t.run();
  assert.equal(t.calls.filter(c=>c[0]==="move").length,3);
  await t.mode("off");
  const recovered=await t.start();
  t.records.get("11").name="用户再次改名";
  for (const event of s.events) {
    const res=await recovered.dispatch({type:"undo",id:event.id});
    assert.equal(res.error,"");
    assert.equal(res.events[0].kind,"restored");
  }
  assert.equal(t.records.get("13").parentId,"11");
  assert.equal(t.records.get("14").parentId,"11");
  assert.equal(t.records.get("15").parentId,"14");
  assert.equal(t.records.get("17").parentId,"16");
});
test("task selection excludes unfinished, malformed, other roots and standalone files",async()=>{
  const t=await setup();await t.mode("preview");await t.mode("auto");
  for(const changes of [{status:1},{status:-1},{parentId:"4"},{id:""},{isDir:false},{addedAt:0},{id:rootId}]) t.finish(changes);
  assert.equal((await t.run()).pending,0);
  assert.deepEqual(t.calls,[]);
  t.records.get("11").parentId="0";t.finish();
  for(let i=0;i<3;i++)await t.run();
  assert.equal(t.svc.status().events[0].kind,"attention");
  assert.deepEqual(t.calls,[]);
});
test("fails closed on duplicate or partial pages, and never empties a whole download",async()=>{
  const t=await setup();
  await t.mode("preview");await t.mode("auto");t.finish();
  const list=t.api.listPage;
  t.api.listPage=async(...a)=>{
    const page=await list(...a);
    if(a[0]==="14") page.total++;
    return page;
  };
  assert.equal((await t.run()).pending,1);
  t.api.listPage=list;
  t.records.get("12").sha1=AD;t.records.get("18").sha1=AD;
  assert.equal((await t.run()).events[0].kind,"attention");
  assert.deepEqual(t.calls,[]);
});
test("post-move lost response is reconciled without resubmission, including after restart",async()=>{
  const t=await setup();await t.mode("preview");await t.mode("auto");t.finish();
  const list=t.api.listPage,move=t.api.move;
  t.api.move=async(id,dest)=>{
    await move(id,dest);
    t.api.listPage=async()=>{throw new Error("connection lost");};
    throw new Error("timeout");
  };
  assert.match((await t.run()).error,/核对/);
  assert.equal(t.db.cleanup.journal.plan.id,"13");
  t.api.listPage=list;t.api.move=move;
  const c=await t.start();
  await c.dispatch({type:"check"});
  while(c.status().busy)await new Promise(setImmediate);
  assert.equal(t.db.cleanup.journal,null);
  assert.equal(t.calls.filter(c=>c[1]==="13").length,1);
  assert.equal(c.status().events.filter(e=>e.canUndo).length,3);
});
test("changed items are not moved, and an undo cannot overwrite a new same-name file",async()=>{
  const t=await setup();await t.mode("preview");await t.mode("auto");t.finish();
  const mkdir=t.api.mkdir;
  t.api.mkdir=async(...a)=>{t.records.get("13").sha1=MAIN;return mkdir(...a);};
  await t.run();
  assert.equal(t.calls.filter(c=>c[0]==="move").length,0);
  const result=await t.run();
  const event=result.events.find(e=>e.name==="宣传");
  assert.ok(event.canUndo);
  t.add(dir("199","11","宣传"));
  const restored=await t.svc.dispatch({type:"undo",id:event.id});
  assert.match(restored.error,/同名/);
  assert.notEqual(t.records.get("14").parentId,"11");
});
test("pause interrupts processing before writes and downgrade works offline",async()=>{
  const t=await setup();await t.mode("preview");await t.mode("auto");t.finish();
  const list=t.api.listPage;
  t.api.listPage=async(...a)=>{await t.mode("off");return list(...a);};
  assert.equal((await t.run()).mode,"off");
  assert.deepEqual(t.calls,[]);
  t.api.listPage=list;await t.mode("preview");await t.mode("auto");
  t.api.taskPage=async()=>{throw new Error("offline")};
  assert.equal((await t.mode("preview")).mode,"preview");
  assert.equal(t.db.cleanup.mode,"preview");
});
test("a changed subtree cannot be restored as if it were the old one",async()=>{
  const t=await setup();await t.mode("preview");await t.mode("auto");t.finish();
  const event=(await t.run()).events.find(e=>e.name==="宣传");
  t.add(file("199","14",MAIN,"新增正文.jpg"));
  const result=await t.svc.dispatch({type:"undo",id:event.id});
  assert.match(result.error,/目录内容变化/);
  assert.notEqual(t.records.get("14").parentId,"11");
});

test("after a crash an uncommitted move is not resent on the next check",async()=>{
  const t=await setup();await t.mode("preview");await t.mode("auto");t.finish();
  const list=t.api.listPage;
  let attempts=0;
  t.api.move=async()=>{
    attempts++;
    t.api.listPage=async()=>{throw new Error("offline")};
    throw new Error("timeout");
  };
  await t.run();
  assert.equal(t.db.cleanup.journal.plan.id,"13");
  t.api.listPage=list;
  const c=await t.start();
  await c.dispatch({type:"check"});
  while(c.status().busy)await new Promise(setImmediate);
  assert.equal(t.db.cleanup.journal,null);
  assert.equal(c.status().pending,0);
  assert.equal(attempts,1);
  assert.equal(t.records.get("13").parentId,"11");
});
