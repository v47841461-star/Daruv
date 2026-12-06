"""Exercise the shipped sharing UI without camera hardware, a browser or Telegram.

Node runs the actual inline JavaScript with deterministic DOM, media and network
adapters. These checks cover permission/transfer boundaries, not visual layout.
"""

import ast
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DRIVER = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
function setup(kind,permission){
 const elements={}, events={}, timers=[], calls={permissions:0,posts:[],stops:0,revoked:[],pending:null};
 function el(id){return elements[id]||(elements[id]={
  id,className:'',textContent:'',innerHTML:'',disabled:false,srcObject:null,
  videoWidth:640,videoHeight:480,readyState:4,src:'',hidden:false,events:{},
  classList:{toggle(name,on){if(name==='hidden')elements[id].hidden=!!on},add(){},remove(){}},
  addEventListener(name,fn){this.events[name]=fn},removeEventListener(name){delete this.events[name]},
  removeAttribute(name){delete this[name]},focus(){},play:async()=>{},
  click(){return this.events.click&&this.events.click()}
 })}
 const stream={getTracks:()=>[{stop(){calls.stops++}}]};
 const document={getElementById:el,createElement(name){
  assert.equal(name,'canvas');return {width:0,height:0,
   getContext:()=>({translate(){},scale(){},drawImage(){}}),
   toBlob(done){done({type:'image/jpeg',payload:'fixture'})}
  }
 }};
 const sandbox={document,window:{isSecureContext:true,addEventListener(name,fn){events[name]=fn}},
  navigator:{mediaDevices:{getUserMedia(){calls.permissions++;return new Promise(resolve=>calls.pending=()=>resolve(stream))}},
   geolocation:{getCurrentPosition(success){calls.permissions++;calls.pending=()=>success({coords:{latitude:55.75124,longitude:37.61842,accuracy:18}})}}},
  URL:{createObjectURL:()=> 'blob:fixture',revokeObjectURL:url=>calls.revoked.push(url)},
  fetch:async(url,options)=>{calls.posts.push({url,options});return {ok:true,json:async()=>({ok:true})}},
  setTimeout(fn){timers.push(fn);return timers.length-1},clearTimeout(id){timers[id]=null},console
 };
 if(permission)sandbox.navigator.permissions={query:async()=>({state:permission})};
 vm.createContext(sandbox);
 vm.runInContext(input.script.replace('__KIND__',kind).replace('__TOKEN__','token_fixture'),sandbox);
 return {el,calls,fireLoad(){if(events.load)events.load({});for(const fn of timers.splice(0))if(fn)fn()}};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
async function prepare(x,kind){
 x.el('start').click();x.calls.pending();await tick();

}
(async()=>{
 for(const kind of ['photo','geo']){
  const x=setup(kind),{el,calls}=x;
  if(input.scenario==='load'){
   x.fireLoad();await tick();
   assert.equal(calls.permissions,0,'opening the page must not ask permission');
   assert.equal(calls.posts.length,0,'opening the page must not transfer data');
   for(const state of ['granted','denied','prompt']){
    const fresh=setup(kind,state);await tick();
    assert.equal(fresh.calls.permissions,state==='prompt'?1:0);
    if(state==='prompt'){fresh.calls.pending();await tick();assert.equal(fresh.el(kind==='photo'?'photo':'geo-preview').hidden,false)}
    assert.equal(fresh.calls.posts.length,0);
   }
  }
  if(input.scenario==='preview'){
   el('start').click();assert.equal(calls.permissions,1);calls.pending();await tick();
   if(kind==='photo'){
    assert.equal(el('feed').hidden,true,'camera should close after the local snapshot');
    assert.equal(el('photo').hidden,false,'snapshot preview must be visible');
    assert.equal(calls.stops,1,'camera must stop after capture');
   }else{
    assert.equal(el('geo-preview').hidden,false);
    assert.equal(el('coordinates').textContent,'55.75124, 37.61842');
   }
   assert.equal(calls.posts.length,0,'browser permission and preview must not auto-send');
   el('cancel').click();assert.equal(calls.posts.length,0);
   assert.equal(el('photo').hidden,true);assert.equal(el('geo-preview').hidden,true);
   if(kind==='photo')assert.deepEqual(calls.revoked,['blob:fixture']);
  }
  if(input.scenario==='send'){
   await prepare(x,kind);assert.equal(calls.posts.length,0);
   await el('send').click();assert.equal(calls.posts.length,1);
   const request=calls.posts[0];
   assert.equal(request.url,'/api/share/'+kind+'/token_fixture');
   assert.equal(request.options.method,'POST');assert.equal(request.options.credentials,'omit');
   assert.equal(request.options.headers['Content-Type'],kind==='photo'?'image/jpeg':'application/json');
   if(kind==='geo')assert.deepEqual(JSON.parse(request.options.body),{lat:55.75124,lon:37.61842,accuracy:18});
   else assert.equal(request.options.body.type,'image/jpeg');
   await el('send').click();assert.equal(calls.posts.length,1,'success must prevent duplicate transfer');
  }
  if(input.scenario==='late'){
   el('start').click();el('cancel').click();calls.pending();await tick();
   assert.equal(calls.posts.length,0);
   if(kind==='photo')assert.equal(calls.stops,1,'late camera permission must stop its stream after cancel');
   else assert.equal(el('geo-preview').hidden,true,'late coordinates must be discarded after cancel');
  }
 }
 process.stdout.write('PASS');
})().catch(error=>{console.error(error);process.exitCode=1});
"""


@unittest.skipUnless(NODE, "Node.js is required to exercise the shipped JavaScript")
class ConsentUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tree = ast.parse((ROOT / "daruv_miniapp_server.py").read_text())
        page = next(
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.AnnAssign)
            and getattr(node.target, "id", "") == "SHARE_PAGE_HTML"
        )
        cls.script = "\n".join(re.findall(r"<script(?:\s[^>]*)?>([\s\S]*?)</script>", page))

    def run_scenario(self, scenario):
        process = subprocess.run(
            [NODE, "-e", DRIVER],
            input=json.dumps({"script": self.script, "scenario": scenario}),
            text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(process.returncode, 0, process.stderr or process.stdout)
        self.assertEqual(process.stdout, "PASS")

    def test_only_fresh_permission_prompt_on_load_and_no_transfer(self):
        self.run_scenario("load")

    def test_preview_precedes_send_and_cancel_discards_local_data(self):
        self.run_scenario("preview")

    def test_explicit_send_preserves_contract_and_prevents_duplicates(self):
        self.run_scenario("send")

    def test_late_permission_callbacks_are_ignored_after_cancel(self):
        self.run_scenario("late")


if __name__ == "__main__":
    unittest.main()
