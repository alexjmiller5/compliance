import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { confirmNative } from '../src/compliance/chrome_tabs.mjs';
function native(ready='READY dialog-1') {
 const child=spawn(process.execPath,['-e',`console.log(${JSON.stringify(ready)});process.stdin.once('data',b=>{console.log('RECEIVED '+b.toString().trim());process.exit(b.toString().trim()==='COMMIT dialog-1'?0:2)});`]);
 let output='';child.stdout.on('data',b=>output+=b);return {child,output:()=>output};
}
test('native confirmation waits for ready then validates fresh data before commit',async()=>{
 const n=native();let checked=false;await confirmNative(n.child,async()=>{assert.match(n.output(),/READY/);checked=true;},'dialog-1');
 assert.equal(checked,true);assert.match(n.output(),/RECEIVED COMMIT dialog-1/);
});
test('member changes while native dialog opens cancel without committing',async()=>{
 const n=native();await assert.rejects(confirmNative(n.child,async()=>{throw Error('Members changed');},'dialog-1'),/Members changed/);
 assert.doesNotMatch(n.output(),/RECEIVED COMMIT/);assert.match(n.output(),/RECEIVED CANCEL/);
});
test('wrong dialog identity is refused before any validation or commit',async()=>{
 const n=native('READY wrong-dialog');let checked=false;await assert.rejects(confirmNative(n.child,async()=>{checked=true;},'dialog-1'),/identity/i);
 assert.equal(checked,false);assert.doesNotMatch(n.output(),/RECEIVED COMMIT/);
});
