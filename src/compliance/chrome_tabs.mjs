#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { createServer } from 'node:net';
import { createHash, randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
const run = promisify(execFile);
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const hash = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
function safeURL(value) {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    url.username = ''; 
    url.password = ''; 
    for (const key of [...url.searchParams.keys()]) url.searchParams.set(key,'REDACTED');
    url.hash = ''; 
    return url.href;
  } catch { return null; }
}
export function normalize(raw, { phoneSession, now=Date.now(), maxAgeHours=24 }={}) {
  const items=[], findings=[], errors=[];
  const sources=Object.fromEntries(['foreign','saved','local'].map(k=>[k,raw[k]?.available===true]));
  for (const [key, available] of Object.entries(sources)) if (!available) errors.push(`${key}: ${raw[key]?.error ?? 'unavailable'}`);
  if (!phoneSession) errors.push('Phone session ID not selected; inventory cannot establish phone coverage');
  let phoneFound=false;
  for (const session of raw.foreign?.sessions ?? []) {
    if (session.tag===phoneSession) phoneFound=true;
    const timestamp=Number(session.timestamp);
    const stale=!Number.isFinite(timestamp) || now-timestamp>maxAgeHours*3600000;
    if (stale && session.tag===phoneSession) errors.push('Selected phone session is stale or has no timestamp');
    items.push({id:session.tag,kind:'foreign_session',title:session.name??'',timestamp:Number.isFinite(timestamp)?timestamp:null,stale,selected_phone:session.tag===phoneSession});
    for (const window of session.windows??[]) for (const tab of window.tabs??[]) {
      const url=typeof tab.url==='object'?tab.url.url:tab.url;
      items.push({id:`${session.tag}:${window.sessionId}:${tab.sessionId}`,kind:'foreign_tab',session_id:session.tag,window_id:window.sessionId,tab_id:tab.sessionId,title:tab.title??'',url:safeURL(url),url_fingerprint:hash(url),stale});
    }
  }
  if (phoneSession && !phoneFound) errors.push('Selected phone session not present in synced sessions');
  const live=raw.local?.groups??[];
  for (const group of live) items.push({id:`local:${group.id}`,kind:'local_group',title:group.title,window_id:group.windowId,ownership:'unknown',members:(raw.local.tabs??[]).filter(t=>t.groupId===group.id).map(t=>({id:t.id,url:safeURL(t.url),url_fingerprint:hash(t.url??null),title:t.title??''}))});
  const records=(raw.saved?.nodes??[]).filter(n=>!n.metadata?.is_deleted).map(n=>n.SPECIFICS?.saved_tab_group).filter(Boolean);
  const guids=records.map(n=>n.guid);
  const missingParents=records.some(n=>n.tab&&!records.some(g=>g.group&&g.guid===n.tab.group_guid));
  if(missingParents){errors.push('Saved sync member records have missing parent groups');sources.saved=false;}
  for (const node of records.filter(n=>n.group)) {
    const members=records.filter(n=>n.tab?.group_guid===node.guid);
    const complete=sources.saved && !!node.guid && guids.filter(id=>id===node.guid).length===1 && members.every(n=>n.guid && typeof n.tab.url==='string' && safeURL(n.tab.url) && guids.filter(id=>id===n.guid).length===1);
    if (!complete) errors.push(`Saved group ${node.guid??'(missing ID)'} membership incomplete`);
    const value={id:node.guid,kind:'saved_group',title:node.group.title??'',ownership:'unknown',local_candidates:live.filter(g=>g.title===node.group.title || (members.length>0 && hash((raw.local.tabs??[]).filter(t=>t.groupId===g.id).map(t=>t.url).sort())===hash(members.map(n=>n.tab.url).sort()))).map(g=>g.id),membership_complete:complete,members:members.map(n=>({id:n.guid,url:safeURL(n.tab.url),url_fingerprint:hash(n.tab.url??null),title:n.tab.title??''})),member_fingerprint:hash(members.map(n=>[n.guid,n.tab.url]).sort((a,b)=>String(a[0]).localeCompare(String(b[0]))))};
    items.push(value);
    findings.push({rule:'browser.group-triage',object_id:value.id,title:value.title,observed:{members:value.members,ownership:'unknown',local_candidates:value.local_candidates},requires_decision:true});
  }
  if(items.some(x=>x.kind==='saved_group'&&!x.membership_complete))sources.saved=false;
  return {domain:'browser',items,findings,sources,coverage:{status:errors.length?(Object.values(sources).some(Boolean)?'partial':'unavailable'):'complete',errors}};
}
// Deliberately separate from the collector envelope: never persist this review response.
export function reviewGroup(raw,id,options={}) {
  const current=normalize(raw,options), group=current.items.find(x=>x.kind==='saved_group'&&x.id===id);
  if(!current.sources.saved||!group?.membership_complete)throw Error('Current saved group coverage unavailable or incomplete');
  return {group,raw_members:raw.saved.nodes.filter(n=>!n.metadata?.is_deleted).map(n=>n.SPECIFICS?.saved_tab_group).filter(n=>n?.tab?.group_guid===id).map(n=>({id:n.guid,title:n.tab.title??'',url:n.tab.url}))};
}
export function validateDeletion(current, expected, { decision, evidence, siblings }={}) {
  if (!['user-approved','confirmed-orphan'].includes(decision) || !evidence?.trim()) throw Error('Deletion requires an explicit decision and evidence');
  if (!current.sources.saved || !current.sources.local) throw Error('Current saved/local coverage unavailable');
  const groups=current.items.filter(x=>x.kind==='saved_group');
  const matches=groups.filter(x=>x.id===expected?.id);
  if (matches.length!==1) throw Error('Stable group identity missing or ambiguous');
  const group=matches[0];
  // Chrome's native menu shows same-titled groups as identical entries, so the one it deletes
  // is any of them; that is only acceptable when every same-titled group is itself approved.
  const sameTitle=groups.filter(x=>x.title===group.title);
  const approved=new Set([group.id,...(siblings??[])]);
  if (sameTitle.length!==1 && !sameTitle.every(x=>approved.has(x.id) && !x.local_candidates.length && x.membership_complete)) throw Error('Native menu title ambiguous');
  if (!group.membership_complete || !expected.membership_complete) throw Error('Membership incomplete');
  if (!group.title || group.title!==expected.title || group.member_fingerprint!==expected.member_fingerprint) throw Error('Group title or members changed; review again');
  if (group.local_candidates.length) throw Error('Open or active group must be reviewed with its owner; closed-group deletion only');
  return group;
}
export async function confirmNative(child, revalidate, nonce) {
  return new Promise((resolve,reject)=>{
    let buffer='', ready=false, committed=false, failure, stderr='';
    const cancel=error=>{failure??=error;child.stdin.end('CANCEL\n');};
    const timer=setTimeout(()=>{cancel(Error('Native confirmation timed out; inspect Chrome before retrying'));child.kill();},45000);
    child.stdin.on('error',()=>{});
    child.stderr.on('data',b=>{stderr+=b;});
    child.stdout.on('data',chunk=>{
      buffer+=chunk;
      while(buffer.includes('\n')) {
        const end=buffer.indexOf('\n'), line=buffer.slice(0,end).trim();buffer=buffer.slice(end+1);
        if(!line.startsWith('READY'))continue;
        if(ready || line!==`READY ${nonce}`){cancel(Error('Native dialog identity mismatch'));continue;}
        ready=true;
        Promise.resolve().then(revalidate).then(()=>{
          if(failure)return;
          committed=true;child.stdin.end(`COMMIT ${nonce}\n`);
        }).catch(cancel);
      }
    });
    child.on('error',error=>{clearTimeout(timer);reject(error);});
    child.on('close',code=>{
      clearTimeout(timer);
      if(failure)reject(failure);
      else if(code!==0||!committed)reject(Error(`Native deletion not confirmed: ${stderr.slice(0,500)}`));
      else resolve();
    });
  });
}
async function connect(port) {
  const version=await (await fetch(`http://127.0.0.1:${port}/json/version`,{signal:AbortSignal.timeout(4000)})).json();
  const ws=new WebSocket(version.webSocketDebuggerUrl); let seq=0; const pending=new Map();
  ws.onmessage=e=>{const m=JSON.parse(e.data), p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(Error(m.error.message)):p.resolve(m.result);}};
  ws.onclose=()=>{for(const p of pending.values()){clearTimeout(p.timer);p.reject(Error('CDP connection closed'));}pending.clear();};
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=()=>reject(Error('CDP connection failed'));});
  const send=(method,params={},sessionId)=>new Promise((resolve,reject)=>{const id=++seq;const timer=setTimeout(()=>{pending.delete(id);reject(Error(`CDP ${method} timed out`));},15000);pending.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params,sessionId}));});
  const evaluate=async(sessionId,expression)=>{const r=await send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true},sessionId);if(r.exceptionDetails) throw Error('Browser page API unavailable');return r.result.value;};
  return {send,evaluate,close:()=>ws.close()};
}
// CHROME_CONTROL_HOST=local: the agent Chrome runs on this machine at CHROME_CONTROL_PORT, no ssh.
export function browserTarget(options) {
  const host=options.host??process.env.CHROME_CONTROL_HOST;
  return host==='local'?{host:undefined,port:options.port??process.env.CHROME_CONTROL_PORT??9222}:{host,port:options.port};
}
export function sessionArgs(groupScript,name,urls,port,extension) {
  if(!groupScript) throw Error('Configure the browser group-script connection (a cdp-group.mjs that owns one tab group per session)');
  return [groupScript,name,...urls,'--port',String(port),...(extension?['--ext',extension]:[])];
}
async function withBrowser(options, action) {
  let {host,port}=browserTarget(options), tunnel, client, name=`claude: compliance ${randomUUID()}`, extensionTarget, owned=false;
  try {
    if(!port){
      if(!host) throw Error('Configure CHROME_CONTROL_HOST or pass an explicit dedicated-profile --port');
      const server=createServer();await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));port=server.address().port;await new Promise(resolve=>server.close(resolve));
      tunnel=spawn('ssh',['-N','-o','ExitOnForwardFailure=yes','-L',`${port}:127.0.0.1:${process.env.CHROME_CONTROL_PORT??9222}`,host],{stdio:'ignore'});
      for(let i=0;i<50;i++){try{const r=await fetch(`http://127.0.0.1:${port}/json/version`,{signal:AbortSignal.timeout(500)});if(r.ok)break;}catch{}if(tunnel.exitCode!==null)throw Error('Configured browser SSH tunnel failed');await pause(100);}
    }
    client=await connect(port);
    owned=true;
    const opened=await run(process.execPath,sessionArgs(options.groupScript,name,['chrome://sync-internals/','chrome://history/syncedTabs'],port,options.extension),{timeout:45000});
    const ids=opened.stdout.match(/targets=([^\s]+)/)?.[1].split(',');if(ids?.length!==2 || ids.some(x=>!x))throw Error('Could not identify owned inspection tabs');
    const sync=(await client.send('Target.attachToTarget',{targetId:ids[0],flatten:true})).sessionId;
    const history=(await client.send('Target.attachToTarget',{targetId:ids[1],flatten:true})).sessionId;
    ({targetId:extensionTarget}=await client.send('Target.createTarget',{url:`chrome-extension://${options.extension??'fcoeoabgfenejglbffodgkkbkcdhcgfn'}/manifest.json`,hidden:true}));
    const extension=(await client.send('Target.attachToTarget',{targetId:extensionTarget,flatten:true})).sessionId;
    for(let i=0;i<50;i++){if(await client.evaluate(extension,'typeof chrome.tabGroups === "object"'))break;await pause(100);}
    const read=async(reviewId)=>{
      const raw={};
      try{raw.local=await client.evaluate(extension,`(async()=>({available:true,groups:await chrome.tabGroups.query({}),tabs:(await chrome.tabs.query({})).map(t=>({id:t.id,groupId:t.groupId,windowId:t.windowId,url:t.url,title:t.title}))}))()`);}catch(e){raw.local={available:false,error:'Extension group inventory unavailable: '+e.message};}
      try{raw.saved=await client.evaluate(sync,`(async()=>{const m=await import('./chrome_sync.js');m.requestDataAndRegisterForUpdates();const types=await new Promise(m.getAllNodes);const type=types.find(t=>t.type==='Saved Tab Group');const rows=[...document.querySelectorAll('tr')].map(r=>[...r.querySelectorAll('td')].map(c=>c.textContent.trim()));const state=rows.find(r=>r[0]==='Saved Tab Group')?.at(-1);const transport=rows.find(r=>r[0]==='Transport State')?.[1];return type?{available:state==='Running'&&transport==='Active',error:'Saved group sync is not running or transport is inactive',nodes:type.nodes.map(n=>({SPECIFICS:{saved_tab_group:n.SPECIFICS?.saved_tab_group},metadata:{is_deleted:n.metadata?.is_deleted}}))}:{available:false,error:'Saved group sync type unavailable or disabled'};})()`);}catch(e){raw.saved={available:false,error:'Saved group sync API unavailable: '+e.message};}
      try{for(let i=0;i<50;i++){const ready=await client.evaluate(history,`!!document.querySelector('history-app')?.identityState_`);if(ready)break;await pause(100);}
        raw.foreign=await client.evaluate(history,`(()=>{const a=document.querySelector('history-app'),d=a?.shadowRoot?.querySelector('history-synced-device-manager');return a&&d?{available:d.isTabsSyncTurnedOn_()&&Array.isArray(a.sessionList_),sessions:a.sessionList_??[],error:'Tab sync disabled or foreign sessions unavailable'}:{available:false,error:'History foreign-session UI unavailable'};})()`);
      }catch(e){raw.foreign={available:false,error:'History foreign-session API unavailable: '+e.message};}
      // Inspection groups belong to this invocation and are removed in finally.
      if(raw.local.available){const mine=raw.local.groups.filter(g=>g.title===name).map(g=>g.id);raw.local.groups=raw.local.groups.filter(g=>g.title!==name);raw.local.tabs=raw.local.tabs.filter(t=>!mine.includes(t.groupId));}
      if(raw.saved.available){const mine=raw.saved.nodes.filter(n=>n.SPECIFICS?.saved_tab_group?.group?.title===name).map(n=>n.SPECIFICS.saved_tab_group.guid);raw.saved.nodes=raw.saved.nodes.filter(n=>!mine.includes(n.SPECIFICS?.saved_tab_group?.guid)&&!mine.includes(n.SPECIFICS?.saved_tab_group?.tab?.group_guid));}
      return reviewId?reviewGroup(raw,reviewId,options):normalize(raw,options);
    };
    return await action({read,client,name,port,targets:ids});
  } finally {
    if(extensionTarget)await client.send('Target.closeTarget',{targetId:extensionTarget}).catch(()=>{});
    let cleanupError;
    if(owned)try{await run(process.execPath,sessionArgs(options.groupScript,name,['--close'],port,options.extension),{timeout:45000});}catch{cleanupError=Error(`Owned browser group cleanup failed: ${name}`);}
    client?.close();tunnel?.kill();if(cleanupError)throw cleanupError;
  }
}
export async function collect(options={}) {
  try{return await withBrowser(options,({read})=>read());}
  catch(error){return {domain:'browser',items:[],findings:[],sources:{foreign:false,saved:false,local:false},coverage:{status:'unavailable',errors:[error.message]}};}
}
async function main() {
  const args=process.argv.slice(2),command=args.shift()??'collect';
  if(command==='--help'||args.includes('--help')){console.log('chrome_tabs.mjs collect [--port N | --host HOST] [--phone-session ID] [--max-age-hours N] [--group-script PATH] [--policy browser.json]\nchrome_tabs.mjs review --group GUID [connection options] (raw URLs, never persist)\nchrome_tabs.mjs delete --group GUID --expected observation.json --decision user-approved|confirmed-orphan --evidence TEXT [--siblings GUID,GUID] [connection options]\nDeletion handles closed saved groups; a shared title needs every same-titled group approved via --siblings (Chrome deletes any one of them), validates current members at the native confirmation dialog, and uses native Chrome controls. Sync is never enabled.');return;}
  const options={};for(let i=0;i<args.length;i+=2){if(!args[i]?.startsWith('--')||args[i+1]===undefined)throw Error('Options require values');options[args[i].slice(2).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=args[i+1];}
  if(typeof options.siblings==='string')options.siblings=options.siblings.split(',').filter(Boolean);
  if(options.policy)Object.assign(options,{...JSON.parse(readFileSync(options.policy,'utf8')),...options});
  if(options.maxAgeHours)options.maxAgeHours=Number(options.maxAgeHours);
  if(command==='collect'){console.log(JSON.stringify(await collect(options)));return;}
  if(command==='review'){if(!options.group)throw Error('--group is required');console.log(JSON.stringify(await withBrowser(options,({read})=>read(options.group))));return;}
  if(command!=='delete')throw Error('Unknown command');
  if(!options.expected||!options.group)throw Error('--expected and --group are required');
  const snapshot=JSON.parse(readFileSync(options.expected,'utf8'));
  const expected=(snapshot.items??snapshot.observation?.items??[]).find(x=>x.kind==='saved_group'&&x.id===options.group);
  if(!expected)throw Error('Expected group not found in supplied observation');
  const result=await withBrowser(options,async({read,client,name,targets})=>{
    validateDeletion(await read(),expected,options);
    const processes=(await client.send('SystemInfo.getProcessInfo')).processInfo;
    const pid=processes.find(p=>p.type==='browser')?.id;if(!pid)throw Error('Actual browser PID unavailable');
    const group=validateDeletion(await read(),expected,options);
    const source=readFileSync(new URL('./chrome_groups.swift',import.meta.url),'utf8');
    const nonce=randomUUID();
    const sameTitled=()=>read().then(r=>r.items.filter(x=>x.kind==='saved_group'&&x.title===group.title).map(x=>x.id));
    const before=await sameTitled();
    // Chrome's AX window title is not a stable identity; the owned window is identified by a
    // distinctive frame set through CDP and matched against AX position/size on the host.
    const {windowId}=await client.send('Browser.getWindowForTarget',{targetId:targets[0]});
    await client.send('Browser.setWindowBounds',{windowId,bounds:{windowState:'normal'}});
    await client.send('Browser.setWindowBounds',{windowId,bounds:{left:53,top:47,width:1013,height:709}});
    await client.send('Target.activateTarget',{targetId:targets[0]});await pause(300);
    const {bounds}=await client.send('Browser.getWindowBounds',{windowId});
    const payload=Buffer.from(JSON.stringify({pid,frame:{x:bounds.left,y:bounds.top,width:bounds.width,height:bounds.height},title:group.title,nonce,allowDuplicates:before.length>1})).toString('base64');
    const {host}=browserTarget(options);
    const quote=value=>"'"+value.replaceAll("'","'\"'\"'")+"'";
    // Source travels as a safely quoted argument, leaving stdin for the confirmation handshake.
    const argv=host?['ssh',host,`swift -e ${quote(source)} ${quote(payload)}`]:['swift','-e',source,payload];
    const child=spawn(argv[0],argv.slice(1),{stdio:['pipe','pipe','pipe']});
    await confirmNative(child,async()=>{validateDeletion(await read(),expected,options);},nonce);
    for(let i=0;i<20;i++){const after=await read();if(!after.sources.saved){await pause(250);continue;}const remaining=new Set(after.items.filter(x=>x.kind==='saved_group').map(x=>x.id));const gone=before.filter(id=>!remaining.has(id));if(gone.length===1)return {deleted:gone[0],requested:group.id,verified:true};if(gone.length>1)throw Error('More than one same-titled group disappeared; inspect Chrome');await pause(250);}
    throw Error('Native action finished but saved group disappearance was not verified');
  });console.log(JSON.stringify(result));
}
if(process.argv[1]===fileURLToPath(import.meta.url))main().catch(error=>{console.error(error.message);process.exitCode=1;});
