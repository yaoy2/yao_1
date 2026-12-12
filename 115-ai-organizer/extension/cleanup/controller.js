"use strict";

// All mutations are serialized in the service worker. A pause may interrupt an
// active pass, but can never make a second move race with an unverified one.
globalThis.CleanupController = (() => {
  const { idOK } = globalThis.CleanupScanner;
  const now = () => Date.now();
  const describe = e => e instanceof Error ? e.message.slice(0,140) : "检查失败，请稍后重试";
  const empty = () => ({
    mode:"off", since:0, page:2, queue:[], done:{}, events:[], vault:"",
    lastCheck:0, notice:"", error:"", journal:null, fails:0, retryAt:0,
  });

  async function create({storage, api, rootId, index, clock=now, update=()=>{}}) {
    const scanner = globalThis.CleanupScanner.create(api,rootId,index);
    const saved = (await storage.get("cleanup")).cleanup;
    const s = saved || empty();
    if (saved && (s.rootId !== rootId || s.version !== 1)) {
      throw new Error("记录属于其他目录或版本，未自动切换");
    }
    s.rootId = rootId;
    s.version = 1;
    let busy = false;
    let cancelled = false;
    let writes = Promise.resolve();
    function persist() {
      const snapshot = structuredClone(s);
      writes = writes.catch(()=>{}).then(()=>storage.set({cleanup:snapshot}));
      return writes;
    }
    function status() {
      return {
        ready:true, mode:s.mode, since:s.since, ruleCount:index.size,
        busy, lastCheck:s.lastCheck, pending:s.queue.length,
        notice:s.notice, error:s.error,
        events:s.events.map(({id, at, kind, name, note})=>({
          id, at, kind, name, note, canUndo:kind==="moved" && !s.journal,
        })),
      };
    }
    function record(kind, name, note, extra={}) {
      const event = {id:crypto.randomUUID(), at:clock(), kind, name, note, ...extra};
      s.events.unshift(event);
      // Never age out the only record that can restore a moved item.
      let recent = 0;
      s.events = s.events.filter(e=>e.kind==="moved" || ++recent<=120);
      return event;
    }
    function active() {
      if (cancelled) throw new Error("已暂停");
    }
    function writing() {
      active();
      if (s.mode !== "auto" || s.journal) throw new Error("暂不允许写入");
    }

    async function reconcile() {
      if (!s.journal) return;
      const {plan, target, eventId} = s.journal;
      const undo = Boolean(eventId);
      try {
        await scanner.verifyLocation(plan,target,undo,true);
      } catch {
        // The request may have failed before it reached 115. Until exactly
        // one complete location is proven, leave the journal in place.
        try {
          await scanner.verifyLocation(plan,target,undo,false);
        } catch {
          throw new Error("上次移动结果待核对，已停止后续移动。请稍后点检查");
        }
        record("attention",plan.name, "已核对仍在原位，不重复提交");
        if (!undo) {
          // The worker may have stopped after saving the intent but before
          // receiving the response. Never automatically resend that request.
          const taskId=plan.path[2];
          s.done[taskId]=true;
          s.queue=s.queue.filter(task=>task.id!==taskId);
        }
        s.journal = null;
        await persist();
        return false;
      }
      if (undo) {
        const event = s.events.find(e=>e.id===eventId);
        if (event) {
          event.kind="restored";
          event.note="已核对原位置";
          delete event.plan;
          delete event.target;
          event.at=clock();
          s.events = [event,...s.events.filter(e=>e.id!==eventId)];
        }
      } else {
        record("moved",plan.name,"已隔离 "+plan.count+" 个文件，可恢复",{plan,target});
      }
      s.journal=null;
      await persist();
      return true;
    }

    async function transfer(plan, target, eventId="") {
      const undo=Boolean(eventId);
      if (s.journal) throw new Error("上次操作尚未核对");
      await scanner.verifyLocation(plan,target,undo,false);
      if (!undo) writing();
      else active();
      s.journal = {plan,target,eventId};
      await persist(); // Never send a move before there is a durable receipt.
      active();
      try {
        await api.move(plan.id, (undo ? plan.path : target).at(-1));
      } catch {
        // A transport error doesn't tell us whether the server committed.
      }
      return reconcile();
    }

    function enqueue(tasks) {
      const queued=new Set(s.queue.map(t=>t.id));
      for (const t of tasks) {
        if (t.status!==2 || !idOK(t.id) || t.isDir===false || t.id===rootId ||
            t.id===s.vault || (t.parentId && t.parentId!==rootId) ||
            !Number.isSafeInteger(t.addedAt) || t.addedAt<=s.since || t.addedAt>clock()+60000 ||
            Object.hasOwn(s.done,t.id) || queued.has(t.id)) continue;
        s.queue.push({id:t.id, tries:0});
        queued.add(t.id);
      }
    }

    async function processFolder(task) {
      const result=await scanner.scan(task.id);
      active();
      if (result.all) {
        record("attention",result.name,"整个下载都命中规则，已保留，请核对");
        return;
      }
      const candidates=result.candidates;
      if (!candidates.length) {
        record("kept",result.name,"没有匹配已知广告的文件");
        return;
      }
      if (s.mode==="preview") {
        for (const p of candidates.slice(0,30)) {
          record("preview",p.name,"匹配 "+p.count+" 个文件 · "+result.name);
        }
        if (candidates.length>30) record("preview",result.name,"共 "+candidates.length+" 项，仅列出前 30 项");
        return;
      }
      writing();
      if (!s.vault) {
        s.vault=await scanner.createVault(writing);
        await persist();
      }
      const byParent=new Map();
      for (const p of candidates) {
        writing();
        const parent=p.path.at(-1);
        if (!byParent.has(parent)) byParent.set(parent,await scanner.bucket(s.vault,parent,writing));
        if (!(await transfer(p,byParent.get(parent)))) {
          record("attention",result.name,"移动未成功，其余项目保留");
          break;
        }
      }
    }

    async function run(manual) {
      if (s.journal) await reconcile();
      active();
      const first = await api.taskPage(1);
      if (manual || !s.lastCheck) {
        await scanner.probe();
        if (first.tasks.length && !first.tasks.some(t=>t.addedAt>0)) {
          throw new Error("无法确认任务添加时间，已停止");
        }
      }
      active();
      if (s.mode==="off") {
        s.notice="自检通过，任务列表和云下载目录可读。未处理历史文件";
        return;
      }
      enqueue(first.tasks);
      // Completed tasks can move between pages. Revisit the front every time
      // and rotate through the rest without pulling the entire history.
      for (let n=0;n<2 && first.pageCount>1;n++) {
        if (s.page>first.pageCount) s.page=2;
        const data=await api.taskPage(s.page);
        active();
        enqueue(data.tasks);
        s.page++;
        if (s.page>first.pageCount) break;
      }
      await persist();
      const stopAt=clock()+90000;
      let processed=0, failed=0;
      const count=Math.min(s.queue.length,8);
      for (let i=0;i<count && s.queue.length && clock()<stopAt;i++) {
        active();
        const task=s.queue[0];
        try {
          await processFolder(task);
          s.done[task.id]=true;
          processed++;
        } catch(e) {
          if (cancelled || s.journal || e.login) throw e;
          failed++;
          task.tries++;
          if (task.tries<3) s.queue.push(task);
          else {
            s.done[task.id]=true;
            record("attention","下载项末号 "+task.id.slice(-6),describe(e));
          }
        }
        active();
        if (s.queue[0]===task) s.queue.shift();
        await persist();
      }
      s.notice=(processed ? "已检查 "+processed+" 个新下载" : "已检查任务，等待新下载")+
        (failed ? "，"+failed+" 项未完成，已保留" : "");
    }

    function launch(fn) {
      if (busy) throw new Error("已有检查在进行");
      busy=true;
      cancelled=false;
      s.error="";
      s.notice="";
      return (async()=>{
        try {
          await fn();
          s.lastCheck=clock();
          s.fails=0;
          s.retryAt=0;
        } catch(e) {
          if (!cancelled) {
            s.error=describe(e);
            s.fails++;
            s.retryAt=clock()+Math.min(30,Math.pow(2,s.fails-1))*60000;
          }
        } finally {
          if (cancelled) s.notice="已暂停，未开始的操作已停止";
          try { await persist(); }
          catch { s.error="本机记录保存失败，已暂停"; s.mode="off"; }
          busy=false;
          update(status());
        }
      })();
    }

    async function dispatch(m) {
      if (m.type==="status") return status();
      if (m.type==="mode" && m.mode==="off") {
        cancelled=true;
        s.mode="off";
        s.since=0;
        s.queue=[];
        s.notice="已暂停";
        await persist();
        update(status());
        return status();
      }
      if (busy) return status();
      if (m.type==="mode") {
        if (!["auto","preview"].includes(m.mode) || (m.mode==="auto" && s.mode!=="preview")) {
          throw new Error("请先启用只读预览");
        }
        if (m.mode===s.mode) return status();
        if (s.mode==="auto" && m.mode==="preview") {
          Object.assign(s,{mode:"preview", since:clock(), queue:[], page:2, done:{},
            notice:"自动隔离已停止，后续只读预览"});
          await persist();
          return status();
        }
        // Enabling auto is not consent to process older preview matches.
        await launch(async()=>{
          const start=clock();
          if (s.journal) await reconcile();
          const first=await api.taskPage(1);
          await scanner.probe();
          if (first.tasks.length && !first.tasks.some(t=>t.addedAt>0)) {
            throw new Error("无法获取任务添加时间，未启用");
          }
          active();
          Object.assign(s,{mode:m.mode, since:start, queue:[],page:2, done:{},
            notice:"已连接 115，只检查此后新添加的下载"});
        });
      } else if (m.type==="undo") {
        const event=s.events.find(e=>e.id===m.id && e.kind==="moved");
        if (!event || s.journal) throw new Error("当前记录不可恢复");
        await launch(async()=>{
          const ok=await transfer(event.plan,event.target,event.id);
          s.notice=ok ? "已恢复至原目录" : "仍在隔离区";
        });
      } else if (m.type==="check" || m.type==="alarm") {
        const manual=m.type==="check";
        if (!manual && (s.mode==="off" || clock()<s.retryAt)) return status();
        const job=launch(()=>run(manual));
        if (!manual) await job;
      } else throw new Error("未知请求");
      return status();
    }
    return {dispatch, status};
  }
  return {create};
})();
