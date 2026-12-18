import test from 'node:test';
import assert from 'node:assert/strict';
import { normalize, validateDeletion, reviewGroup, sessionArgs, browserTarget } from '../src/compliance/chrome_tabs.mjs';
const now = Date.parse('2026-01-02T00:00:00Z');
const group = (guid, title='Reading') => ({SPECIFICS:{saved_tab_group:{guid,group:{title,color:1}}}});
const tab = (guid, owner, url='https://example.com/') => ({SPECIFICS:{saved_tab_group:{guid,tab:{group_guid:owner,url,title:'Example'}}}});
const base = () => ({foreign:{available:true,sessions:[{tag:'phone-1',timestamp:now,windows:[{sessionId:4,tabs:[{sessionId:8,url:'https://example.com/',title:'Example'}]}]}]},saved:{available:true,nodes:[group('g1'),tab('t1','g1')]},local:{available:true,groups:[],tabs:[]}});
const collect = data => normalize(data,{phoneSession:'phone-1',now});
test('enumerates closed saved groups and foreign tabs with stable IDs and member URLs',()=>{
  const result=collect(base()); assert.equal(result.coverage.status,'complete');
  const g=result.items.find(x=>x.id==='g1'); assert.equal(g.kind,'saved_group'); assert.equal(g.members[0].url,'https://example.com/'); assert.equal(g.ownership,'unknown');
  assert.ok(result.items.some(x=>x.id==='phone-1:4:8'));
  assert.ok(result.findings.every(x=>x.requires_decision));
});
test('missing selected phone and unavailable saved sync are partial, never empty success',()=>{
  const data=base();data.foreign.sessions=[];data.saved={available:false,error:'Saved group sync disabled'};
  const r=collect(data);assert.equal(r.coverage.status,'partial');assert.ok(r.coverage.errors.length>=2);
});
test('old sources are partial and group names or closed state never prove orphan',()=>{
  const data=base();data.foreign.sessions[0].timestamp=now-172800000;data.saved.nodes[0]=group('g1','claude: old session');
  const r=collect(data);assert.equal(r.coverage.status,'partial');assert.equal(r.items.find(x=>x.id==='g1').ownership,'unknown');
});
test('deleted nodes ignored, duplicate titles preserved, incomplete members distinct from empty',()=>{
  const data=base();data.saved.nodes.push(group('g2'),group('g3','Empty'),{...tab('t2','g2'),metadata:{is_deleted:true}});
  let r=collect(data);assert.equal(r.items.find(x=>x.id==='g2').members.length,0);assert.equal(r.items.find(x=>x.id==='g2').membership_complete,true);
  data.saved.nodes.push(tab('broken','g3',null)); r=collect(data);assert.equal(r.items.find(x=>x.id==='g3').membership_complete,false);assert.equal(r.coverage.status,'partial');
});
test('deletion validates exact GUID/title/member set, refuses duplicate names and active or uncertain matches',()=>{
  const expected=collect(base()).items.find(x=>x.id==='g1');
  assert.equal(validateDeletion(collect(base()),expected,{decision:'user-approved',evidence:'Explicit group decision'}).id,'g1');
  const data=base();data.saved.nodes.push(group('g2'));assert.throws(()=>validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved'}),/ambiguous/i);
  data.saved.nodes.pop();data.saved.nodes[1]=tab('t1','g1','https://example.org/');assert.throws(()=>validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved'}),/changed/i);
  assert.throws(()=>validateDeletion(collect(base()),expected,{decision:'confirmed-orphan'}),/evidence/i);
  data.saved.nodes[1]=tab('t1','g1');data.local.groups=[{id:3,title:'Reading',windowId:4}];data.local.tabs=[{id:9,groupId:3,url:'https://example.com/'}];
  assert.throws(()=>validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved'}),/open|active/i);
});
test('deletion refuses unavailable saved inventory even with an old matching record',()=>{
 const r=collect(base()),expected=r.items.find(x=>x.id==='g1');r.sources.saved=false;
 assert.throws(()=>validateDeletion(r,expected,{decision:'user-approved',evidence:'Approved'}),/coverage/i);
});
test('disabled or disconnected sync cannot authorize cached saved-group deletion',()=>{
 const data=base();data.saved.available=false;data.saved.error='Saved group sync is not running';
 const r=collect(data);assert.equal(r.sources.saved,false);assert.equal(r.items.find(x=>x.id==='g1').membership_complete,false);
});
test('URL secrets are redacted while exact member fingerprints detect secret-bearing URL changes',()=>{
 const data=base();data.saved.nodes[1]=tab('t1','g1','https://example.com/?token=secret-one');
 const a=collect(data).items.find(x=>x.id==='g1');assert.ok(!JSON.stringify(a).includes('secret-one'));
 data.saved.nodes[1]=tab('t1','g1','https://example.com/?token=secret-two');const b=collect(data).items.find(x=>x.id==='g1');assert.notEqual(a.member_fingerprint,b.member_fingerprint);
});
test('renamed open local group with matching members is still protected',()=>{
 const data=base();const expected=collect(data).items.find(x=>x.id==='g1');
 data.local.groups=[{id:3,title:'New title',windowId:4}];data.local.tabs=[{id:9,groupId:3,url:'https://example.com/'}];
 assert.throws(()=>validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved'}),/open|active/i);
});
test('orphan sync member records make saved coverage incomplete and prevent deletion',()=>{
 const expected=collect(base()).items.find(x=>x.id==='g1'),data=base();data.saved.nodes.push(tab('dangling','missing-group'));
 const r=collect(data);assert.equal(r.coverage.status,'partial');assert.throws(()=>validateDeletion(r,expected,{decision:'user-approved',evidence:'Approved'}),/coverage/i);
});
test('all query values, fragments and userinfo are removed from every observed URL',()=>{
 const raw='https://user-secret:password-secret@example.com/page?session=session-secret&access_key=access-secret&q=query-secret#fragment-secret';
 const data=base();data.saved.nodes[1]=tab('t1','g1',raw);data.foreign.sessions[0].windows[0].tabs[0].url=raw;
 data.local.groups=[{id:3,title:'Local',windowId:4}];data.local.tabs=[{id:9,groupId:3,url:raw}];
 const text=JSON.stringify(collect(data));for(const secret of ['user-secret','password-secret','session-secret','access-secret','query-secret','fragment-secret'])assert.ok(!text.includes(secret),secret);
});

test('raw member URLs are available only in targeted on-demand review',()=>{
 const data=base();data.saved.nodes[1]=tab('t1','g1','https://example.com/?session=review-secret');
 data.saved.nodes.push(group('g2','Other'),tab('t2','g2','https://example.org/?session=other-secret'));
 const review=reviewGroup(data,'g1',{phoneSession:'phone-1',now});
 assert.equal(review.raw_members[0].url,'https://example.com/?session=review-secret');assert.ok(!JSON.stringify(review).includes('other-secret'));
 assert.ok(!JSON.stringify(collect(data)).includes('review-secret'));
});

test('configured extension reaches both session creation and teardown commands',()=>{
 for(const urls of [['chrome://sync-internals/'],['--close']]) {
  const args=sessionArgs('/fixture/cdp-group.mjs','session',urls,1234,'fixture-extension');
  assert.equal(args[0],'/fixture/cdp-group.mjs');
  assert.equal(args[args.indexOf('--ext')+1],'fixture-extension');assert.equal(args[args.indexOf('--port')+1],'1234');
 }
});

test('a missing group script is a configuration error, never a guessed path',()=>{
  assert.throws(()=>sessionArgs(undefined,'session',[],1234),/group-script/);
});

test('same-titled groups are deletable only when every one of them is approved and closed',()=>{
  const data=base();data.saved.nodes.push(group('g2'),tab('t2','g2'));
  const expected=collect(base()).items.find(x=>x.id==='g1');
  assert.throws(()=>validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved'}),/ambiguous/i);
  assert.equal(validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved',siblings:['g2']}).id,'g1');
  data.local.groups=[{id:7,title:'Reading',color:'blue',windowId:1}];data.local.tabs=[{id:1,groupId:7,windowId:1,url:'https://example.com/',title:'Example'}];
  assert.throws(()=>validateDeletion(collect(data),expected,{decision:'user-approved',evidence:'Approved',siblings:['g2']}),/ambiguous|open|active/i);
});
test('CHROME_CONTROL_HOST=local drives this machine at its port, never ssh to "local"',()=>{
  const saved={...process.env};
  try{
    process.env.CHROME_CONTROL_HOST='local';delete process.env.CHROME_CONTROL_PORT;
    assert.deepEqual(browserTarget({}),{host:undefined,port:9222});
    assert.deepEqual(browserTarget({port:'9333'}),{host:undefined,port:'9333'});
    process.env.CHROME_CONTROL_HOST='mini';
    assert.deepEqual(browserTarget({}),{host:'mini',port:undefined});
    assert.deepEqual(browserTarget({port:'9223'}),{host:'mini',port:'9223'});
  }finally{process.env=saved;}
});
