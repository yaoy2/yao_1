"use strict";
importScripts("rules.js", "client.js", "scanner.js", "controller.js");

const ALARM="cleanup-115";
let controller;
let lastRequest=0;
let pauseSerial=0;

function update(status) {
  const badge = status.error ? "!" : status.mode==="auto" ? "开" : status.mode==="preview" ? "读" : "";
  chrome.action.setBadgeText({text:badge});
  chrome.action.setBadgeBackgroundColor({color:status.error ? "#ac3f32" : "#12635d"});
}

async function schedule(status) {
  if (status.mode==="off") {
    await chrome.alarms.clear(ALARM);
  } else if (!await chrome.alarms.get(ALARM)) {
    chrome.alarms.create(ALARM,{periodInMinutes:1});
  }
  update(status);
}

async function openController() {
  let config;
  try {
    const response=await fetch(chrome.runtime.getURL("local.json"));
    config=await response.json();
  } catch {
    throw new Error("缺少本机规则，请加载已打包的插件目录");
  }
  const index=CleanupRules.parse(config.book);
  const api={};
  for (const [name,fn] of Object.entries(CleanupClient)) {
    // One request at a time, including writes and verification.
    api[name]=async (...args)=>{
      const serial=pauseSerial;
      const wait=lastRequest+550-Date.now();
      if (wait>0) await new Promise(resolve=>setTimeout(resolve,wait));
      if (serial!==pauseSerial && (name==="mkdir" || name==="move")) throw new Error("已暂停");
      lastRequest=Date.now();
      return fn(...args);
    };
  }
  return CleanupController.create({
    api, rootId:config.rootId, index, storage:chrome.storage.local, update,
  });
}

function getController() {
  if (!controller) controller=openController().catch(e=>{ controller=null; throw e; });
  return controller;
}

async function handle(message) {
  try {
    const service=await getController();
    const result=await service.dispatch(message);
    if (message.type==="mode") await schedule(result);
    return result;
  } catch(e) {
    if (message.type!=="status") return {failure:e.message};
    return {mode:"off", ready:false, ruleCount:0, since:0, lastCheck:0, pending:0,
      busy:false, notice:"", error:e.message, events:[]};
  }
}

async function startup() {
  const status=await handle({type:"status"});
  await schedule(status);
  if (status.mode!=="off") await handle({type:"alarm"});
}
chrome.runtime.onInstalled.addListener(startup);
chrome.runtime.onStartup.addListener(startup);
chrome.alarms.onAlarm.addListener(alarm=>{
  if (alarm.name===ALARM) return handle({type:"alarm"});
});
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL("popup.html") ||
      !["status","check","mode","undo"].includes(message?.type)) return false;
  if (message.type==="mode" && message.mode==="off") pauseSerial++;
  handle(message).then(reply);
  return true;
});
