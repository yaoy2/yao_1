"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const path=require("node:path");
const fs=require("node:fs");
const vm=require("node:vm");
const base=process.env.CLEANUP_PACKAGE || path.join(__dirname,"../extension/cleanup");
const source=n=>fs.readFileSync(path.join(base,n),"utf8");
const manifest=JSON.parse(source("manifest.json"));
const testData=process.env.CLEANUP_PACKAGE ? JSON.parse(source("local.json")) : {
  rootId:"1000000000000000001",book:{version:1,keys:["F".repeat(40)+":456"]},
};

async function setup(missing=false) {
  const db={},events={},alarms=new Map(),requests=[];
  const event=name=>({addListener:f=>{events[name]=f;}});
  const url=n=>"chrome-extension://fixture/"+n;
  const chrome={
    runtime:{getURL:url,id:"fixture",onStartup:event("startup"),onInstalled:event("install"),onMessage:event("message")},
    action:{setBadgeText(){},setBadgeBackgroundColor(){}},
    alarms:{onAlarm:event("alarm"),clear:async n=>alarms.delete(n),create:(n,v)=>alarms.set(n,v),get:async n=>alarms.get(n)},
    storage:{local:{get:async()=>structuredClone(db),set:async v=>Object.assign(db,structuredClone(v))}},
  };
  const response=data=>new Response(JSON.stringify(data));
  const fetch=async (address,opts)=>{
    if(address===url("local.json")) {
      if(missing) throw new Error("not packaged");
      return response(testData);
    }
    const u=new URL(address);
    requests.push([u.pathname,opts.method]);
    assert.equal(opts.credentials,"include");
    assert.ok(manifest.host_permissions.includes(u.origin+"/*"));
    if(u.hostname==="clouddownload.115.com" && opts.body.get("ac")==="task_lists")
      return response({state:true,tasks:[],page_count:0});
    const id=testData.rootId;
    if(u.pathname==="/files" && u.searchParams.get("cid")===id)
      return response({state:true,count:1,path:[{cid:"0"},{cid:id,name:"云下载"}],
        data:[{pid:id,cid:"123",n:"示例"}]});
    throw new Error("unexpected route");
  };
  const context=vm.createContext({URL,URLSearchParams,AbortController,setTimeout,clearTimeout,fetch,
    structuredClone,chrome,crypto,TextEncoder,importScripts:(...scripts)=>scripts.forEach(load)});
  function load(name){ vm.runInContext(source(name),context,{filename:name}); }
  load(manifest.background.service_worker);
  const message=m=>new Promise(resolve=>{
    assert.equal(events.message(m,{id:"fixture",url:url("popup.html")},resolve),true);
  });
  return {events,alarms,db,requests,message};
}

test("installed extension stays idle, schedules one alarm on preview, and pause survives startup",async()=>{
  const t=await setup();
  await t.events.install();
  assert.deepEqual(t.requests,[]);
  assert.equal(t.alarms.size,0);
  const status=await t.message({type:"status"});
  assert.equal(status.ready,true);
  assert.equal(status.ruleCount,testData.book.keys.length);
  assert.equal(status.mode,"off");
  const res=await t.message({type:"mode",mode:"preview"});
  assert.equal(res.error,"");
  assert.equal(res.mode,"preview");
  assert.equal(t.alarms.size,1);
  assert.deepEqual(t.requests,[["/web/","POST"],["/files","GET"]]);
  await t.message({type:"mode",mode:"off"});
  await t.events.startup();
  assert.equal(t.alarms.size,0);
  assert.equal(t.requests.length,2);
  assert.equal(t.events.message({type:"mode",mode:"auto"},{id:"other",url:"https://115.com/"},()=>{}),false);
  assert.equal(t.db.cleanup.mode,"off");
});
test("no user data in source and no requests when the private configuration is absent",async()=>{
  if(!process.env.CLEANUP_PACKAGE)assert.equal(fs.existsSync(path.join(base,"local.json")),false);
  const t=await setup(true);
  await t.events.install();
  assert.equal((await t.message({type:"status"})).ready,false);
  assert.equal(t.requests.length,0);
  assert.equal(t.alarms.size,0);
});
