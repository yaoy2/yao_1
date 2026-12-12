"use strict";

// Read the complete subtree before proposing moves. The task's own directory
// may be renamed by a companion extension, so its name is never an identifier.
globalThis.CleanupScanner = (() => {
  const RULES = globalThis.CleanupRules;
  const VAULT = "【广告隔离】";
  const idOK = s => typeof s === "string" && /^[1-9]\d{0,22}$/.test(s);
  const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
  function requireOK(test, message) {
    if (!test) throw new Error(message);
  }

  function create(api, rootId, index) {
    requireOK(idOK(rootId) && index.size > 0, "请先绑定云下载目录和指纹库");
    const root = ["0", rootId];

    function location(page, expected) {
      const path = page.path;
      requireOK(Array.isArray(path) && same(path.map(p => p.id), expected) &&
        path[1].name === "云下载", "目录已移动或账号不匹配，已停止");
      return path;
    }

    async function probe() {
      const page = await api.listPage(rootId, 0, 1);
      location(page, root);
      requireOK(page.total > 0 && page.items.length > 0, "云下载为空或不可见，请检查登录和隐藏状态");
    }

    async function list(path) {
      const id = path.at(-1);
      const ids = new Set();
      let total, firstPath;
      const items = [];
      do {
        const page = await api.listPage(id, items.length, 500);
        const current = location(page, path);
        if (total === undefined) {
          total = page.total;
          firstPath = current;
        }
        requireOK(Number.isSafeInteger(total) && total >= 0 && total <= 30000 &&
          page.total === total && (page.items.length || !total), "分页不完整或目录变化，稍后重查");
        for (const item of page.items) {
          requireOK(idOK(item.id) && !ids.has(item.id) && item.parentId === id &&
            typeof item.isDir === "boolean" && item.name && !path.includes(item.id),
            "条目标识重复或归属不明，已跳过");
          ids.add(item.id);
          items.push(item);
        }
        requireOK(items.length <= total, "实际条目数与网盘统计不一致");
      } while (items.length < total);
      return { items, path: firstPath };
    }

    // The fingerprint of a directory commits to every child, including its ID,
    // name, content and size. An unreadable, empty or mixed folder cannot qualify.
    async function walk(path, budget) {
      requireOK(path.length <= 14 && --budget.dirs >= 0, "目录层级或数量较多，留待人工检查");
      const folder = await list(path);
      requireOK((budget.items -= folder.items.length) >= 0, "单次下载内容过多，已保留");
      if (path.length === 3) {
        requireOK(folder.path[2].name !== VAULT && folder.items.length > 0, "下载目录为空或正在更新");
      }
      const entries = [];
      let all = folder.items.length > 0;
      const candidates = [];
      let files = 0;
      for (const item of folder.items) {
        requireOK(!budget.seen.has(item.id), "多个目录含有同一条目，已停止");
        budget.seen.add(item.id);
        const sub = item.isDir ? await walk(path.concat(item.id), budget) : null;
        const known = sub ? sub.all : RULES.matches(index, item);
        const proof = sub ? sub.digest : RULES.key(item.sha1, item.size);
        const count = sub ? sub.files : 1;
        files += count;
        entries.push([item.id, item.name, item.isDir, proof]);
        if (known) {
          candidates.push({ id:item.id, name:item.name, dir:item.isDir, path, proof, count });
        } else {
          all = false;
          if (sub) candidates.push(...sub.candidates);
        }
      }
      entries.sort((a,b) => a[0].localeCompare(b[0]));
      const digest = await sha256(entries);
      return { digest, all, files, candidates, name: folder.path.at(-1).name };
    }

    async function sha256(value) {
      const bits = new TextEncoder().encode(JSON.stringify(value));
      const bytes = await crypto.subtle.digest("SHA-256", bits);
      return Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2,"0")).join("");
    }
    const budget = () => ({ dirs: 125, items: 15000, seen: new Set() });

    async function scan(taskId) {
      requireOK(idOK(taskId) && taskId !== rootId, "下载目录无效");
      const found = await walk(root.concat(taskId), budget());
      // Never move the download itself, or empty a download with no known remainder.
      return { ...found, candidates: found.all ? [] : found.candidates };
    }

    function validPlan(plan) {
      requireOK(idOK(plan.id) && plan.path.length >= 3 && same(plan.path.slice(0,2), root) &&
        plan.path.slice(2).every(idOK) && !plan.path.includes(plan.id) &&
        new Set(plan.path).size === plan.path.length && plan.name && plan.proof,
        "原目录记录不完整，已停止");
    }

    async function checkItem(plan, path, item) {
      requireOK(item && item.name === plan.name && item.isDir === plan.dir &&
        item.id === plan.id && item.parentId === path.at(-1), "文件已变化，未操作");
      if (item.isDir) {
        const sub = await walk(path.concat(plan.id), budget());
        requireOK(sub.digest === plan.proof && sub.files === plan.count, "目录内容变化，未操作");
      } else {
        requireOK(RULES.key(item.sha1,item.size) === plan.proof, "文件指纹已变化，未操作");
      }
    }

    // Only use direct, unambiguous children, never a name-based path search.
    async function ensure(parent, name, allowWrite) {
      const before = await list(parent);
      if (parent.length === 3) requireOK(before.path[2].name === VAULT, "隔离区已改名");
      const hits = before.items.filter(i => i.name === name);
      requireOK(!hits.length || (hits.length === 1 && hits[0].isDir), "隔离目录有同名冲突");
      if (hits.length) return hits[0].id;
      allowWrite();
      const id = await api.mkdir(parent.at(-1), name);
      requireOK(idOK(id) && !parent.includes(id), "未能确认新目录标识");
      const dest = location(await api.listPage(id,0,1), parent.concat(id));
      requireOK(dest.at(-1).name === name, "新目录未通过核验");
      return id;
    }

    async function createVault(allowWrite) {
      return ensure(root, VAULT, allowWrite);
    }
    async function bucket(vaultId, parentId, allowWrite) {
      requireOK(idOK(vaultId) && idOK(parentId), "隔离目录标识无效");
      return root.concat(vaultId, await ensure(root.concat(vaultId), parentId, allowWrite));
    }

    async function verifyLocation(plan, target, undo, after) {
      validPlan(plan);
      requireOK(target.length === 4 && same(target.slice(0,2),root) && target.slice(2).every(idOK) &&
        target.slice(2).every(id => !plan.path.includes(id) && id !== plan.id), "隔离路径不正确");
      const source = await list(plan.path);
      const vault = await list(target);
      requireOK(vault.path[2].name === VAULT && vault.path[3].name === plan.path.at(-1) &&
        source.path[2].name !== VAULT, "隔离区或来源发生变化");
      const inVault = undo !== after;
      const [present, absent] = inVault ? [vault, source] : [source, vault];
      requireOK(!absent.items.some(v => v.id === plan.id), "来源和目标的记录不一致");
      if (!after) {
        requireOK(!absent.items.some(v => v.name.normalize("NFC").toLowerCase() ===
          plan.name.normalize("NFC").toLowerCase()), "目标已有同名文件，保留原位");
        if (!undo) requireOK(source.items.length > 1, "保留原目录最后一项，未移动");
      }
      await checkItem(plan, inVault ? target : plan.path, present.items.find(v=>v.id===plan.id));
    }

    return { probe, scan, createVault, bucket, verifyLocation };
  }
  return Object.freeze({ create, idOK });
})();
