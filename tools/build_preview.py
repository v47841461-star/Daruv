#!/usr/bin/env python3
"""Build a self-contained, offline review copy of the actual Mini App.

Run: python tools/build_preview.py
Then open docs/preview/index.html in a browser. No server, Telegram account,
database, package installation or internet connection is needed.
"""

import ast
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from daruv_preferences import render_style_examples
OUTPUT = ROOT / "docs" / "preview" / "index.html"
POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data: blob:; media-src data: blob:; connect-src 'none'; "
    "font-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
)

# Injected before production JavaScript; all responses are fictional, in memory.
ADAPTER = r"""
(function(){
'use strict';
const logo=__LOGO__, now=Math.floor(Date.now()/1000), day=86400;
const me={id:1001,bot:'daruv_bot',connected:true,referrals:2,feedback_reasons:{settings:'Не нашёл настройки',value:'Не понял, зачем Plus',other:'Другая причина'},preferences:{style:'natural',sound:false},name:'Алекс · демо',username:'daruv_demo',photo:logo,
 plus:{state:'active',days:24,until:now+24*day},balance:120,chats:3,admin:true,music:null,
 prices:{unlimited:349,'30d':149,'7d':49}};
const users=[{id:1001,name:me.name,username:me.username,plus:me.plus,balance:120,spent:149},
 {id:1002,name:'Мария · пример',username:'demo_maria',plus:{state:'forever'},balance:40,spent:349},
 {id:1003,name:'Саша · пример',username:'demo_sasha',plus:{state:'none'},balance:0,spent:0}];
const chats=[{id:21,name:'Дизайн Daruv · пример',username:'demo_design',del:1,last:{t:'Посмотрим новое оформление?',ts:now-120,d:false,o:false}},
 {id:22,name:'Аня · пример',username:'demo_anna',del:2,last:{t:'Увидимся завтра',ts:now-3600,d:true,o:false}},
 {id:23,name:'Команда · пример',username:null,del:0,last:{t:'Спасибо, всё работает',ts:now-day,d:false,o:true}}];
const messages=[{id:1,ts:now-1800,k:'text',f:null,t:'Привет! Посмотрим новое оформление?',o:false,d:false,e:false},
 {id:2,ts:now-1500,k:'text',f:null,t:'Да. Открой каталог, профиль и подписку — всё можно посмотреть здесь.',o:true,d:false,e:false},
 {id:3,ts:now-1200,k:'text',f:null,t:'Это пример удалённого сообщения.',o:false,d:true,e:false},
 {id:4,ts:now-600,k:'text',f:null,t:'А это изменённое сообщение. Данные в этом превью вымышлены.',o:false,d:false,e:true}];
let lastBackup=now-3600;
const auto={afk:false,afk_text:'',mode:{text:'',delayed:false}};
const response=(data,status=200)=>Promise.resolve(new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}}));
function note(text){const n=document.getElementById('preview-notice');if(n)n.textContent=text;if(typeof window.toast==='function')window.toast(text)}
function stats(){return {users:users.length,connected:3,plus:users.filter(u=>u.plus.state!=='none').length,stars:498}}
window.fetch=function(input,options){
 const url=new URL(typeof input==='string'?input:input.url,'https://offline-preview.invalid'),path=url.pathname;
 let body={};try{body=JSON.parse(options&&options.body||'{}')}catch(e){}
 if(path==='/api/shop/open'||path==='/api/feedback')return response({ok:true});
 if(path==='/api/bonus/redeem'){
  if(me.plus.state==='forever')return response({status:'forever'});
  if(me.discoveryRedeemed)return response({status:'already'});
  const until=Math.max(Math.floor(Date.now()/1000),me.plus.until||0)+86400;
  me.plus={state:'active',until,days:Math.ceil((until-Date.now()/1000)/86400)};
  me.discoveryRedeemed=true;return response({status:'granted'});
 }
 if(path==='/api/preferences'){me.preferences={style:'natural',sound:false,...me.preferences,[body.key]:body.value};return response(me.preferences)}
 if(path==='/api/peer'){const c=chats.find(c=>String(c.id)===url.searchParams.get('id'));return response(c?{...c,bio:'Демонстрационный профиль Daruv'}:{},c?200:404)}
 if(path==='/api/me')return response(me);
 if(path==='/api/auto'){
  if(body.section==='home')auto.mode={text:body.text,delayed:!!body.text.trim()};
  return response(auto);
 }
 if(path==='/api/chats')return response({locked:me.plus.state==='none',chats:me.plus.state==='none'?[]:chats});
 if(path==='/api/chat')return response({messages});
 if(path==='/api/invoice')return response({link:'preview://invoice/'+String(body.plan||'')});
 if(path==='/api/admin/storage')return response({configured_for_persistence:true,database_exists:true,integrity:'ok',
  users:users.length,active_subscriptions:stats().plus,custom_photos:4,latest_backup:lastBackup,
  backup_count:2,music:false,needs_backup:false,warning:null});
 if(path==='/api/admin/users'){
  const q=(url.searchParams.get('q')||'').toLowerCase();
  return response({stats:stats(),users:users.filter(u=>(u.name+' '+u.username+' '+u.id).toLowerCase().includes(q))});
 }
 if(path==='/api/admin/action'){
  const u=users.find(u=>u.id===Number(body.user_id));if(!u)return response({error:'not_found'},404);
  const value=Number(body.value||0);
  if(body.action==='grant')u.plus=value===-1?{state:'forever'}:{state:'active',days:value,until:now+value*day};
  if(body.action==='revoke')u.plus={state:'none'};
  if(body.action==='add')u.balance+=value;
  if(body.action==='sub')u.balance=Math.max(0,u.balance-value);
  if(u.id===me.id){me.plus=u.plus;me.balance=u.balance}
  note('Изменены только тестовые данные в этой вкладке.');return response({user:u});
 }
 if(path==='/api/admin/backups')return response({files:[
  {name:'DEMO_backup_latest.zip',created:'Пример · UTC',size_mb:2.4},
  {name:'DEMO_legacy_backup.db',created:'Пример · UTC',size_mb:1.2}]});
 if(path==='/api/admin/backup/create'){lastBackup=Math.floor(Date.now()/1000);return response({name:'DEMO_backup_latest.zip'})}
 note('Предпросмотр: сетевой запрос отключён.');return response({error:'offline_preview'},404);
};
// Additional transport/link guards; CSP also rejects every network connection.
window.XMLHttpRequest=function(){throw new Error('Offline preview: networking is disabled')};
window.open=function(){note('Предпросмотр: внешние ссылки отключены.');return null};
const noLink=()=>note('Предпросмотр: внешние ссылки отключены.');
window.Telegram={WebApp:{initData:'offline-preview',initDataUnsafe:{user:{id:me.id,first_name:me.name,username:me.username}},
 ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},disableVerticalSwipes(){},
 HapticFeedback:{impactOccurred(){},notificationOccurred(){}},BackButton:{show(){},hide(){},onClick(){}},
 openLink:noLink,openTelegramLink:noLink,
 openInvoice(link,callback){note('Предпросмотр: оплата отключена, звёзды не списываются.');if(callback)callback('cancelled')},
 showConfirm(text,callback){if(callback)callback(window.confirm('Только тестовые данные.\n\n'+text))}
}};
document.addEventListener('click',function(event){
 const target=event.target.closest&&event.target.closest('a,[data-mus]');if(!target)return;
 if(target.hasAttribute('data-mus')){event.preventDefault();event.stopImmediatePropagation();note('Предпросмотр: загрузка музыки отключена.');return}
 const href=target.getAttribute('href')||'';
 if(!href.startsWith('#')){event.preventDefault();event.stopImmediatePropagation();noLink()}
},true);
window.__daruvPreviewReady=function(){
 const originalAvatar=window.avatar;
 window.avatar=function(name,id,src){return originalAvatar(name,id,src&&src.startsWith('/api/')?'':src)};
 window.downloadBackup=function(){note('Предпросмотр: настоящая резервная копия не создаётся.');return Promise.resolve()};
 document.getElementById('preview-access').addEventListener('change',function(){
  me.plus=this.value==='forever'?{state:'forever'}:this.value==='active'?{state:'active',days:24,until:now+24*day}:{state:'none'};
  users[0].plus=me.plus;
  window.loadMe().then(function(){if(window.TAB==='chats')window.loadChats()});
  note('Предпросмотр · только тестовые данные');
 });
};
})();
"""

BANNER = """
<aside class="preview-banner" aria-label="Режим предварительного просмотра">
  <div><strong>Предпросмотр · тестовые данные</strong><span id="preview-notice" role="status">Без сети, реальной оплаты и изменений в боте.</span></div>
  <label for="preview-access">Доступ <select id="preview-access"><option value="none">Бесплатный</option><option value="active" selected>Plus</option><option value="forever">Навсегда</option></select></label>
</aside>
"""
PREVIEW_STYLE = """
.preview-banner{position:relative;z-index:45;max-width:516px;margin:12px auto 0;padding:12px 14px;display:flex;align-items:center;justify-content:space-between;gap:12px;border:1px solid #e8bd6d55;border-radius:16px;background:#29241c;color:#f1d4a0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;box-sizing:border-box}
.preview-banner strong{display:block;font-size:11px;font-weight:650;line-height:1.5}.preview-banner span{display:block;font-size:10px;line-height:1.5;color:#c5b794;max-width:310px;margin-top:3px}.preview-banner label{display:flex;flex-direction:column;gap:4px;font-size:9px;flex-shrink:0}.preview-banner select{color:#f4e3bf;background:#3c3425;border:1px solid #c5aa7544;border-radius:7px;padding:4px;font:inherit;font-size:12px;max-width:105px}.preview-banner select:focus-visible{outline:2px solid #ffe4b2;outline-offset:3px}@media(max-width:560px){.preview-banner{margin:10px 16px 0}}
"""


def build_preview():
    tree = ast.parse((ROOT / "daruv_miniapp_server.py").read_text())
    html = next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and getattr(node.target, "id", "") == "MINI_APP_HTML"
    )
    html = render_style_examples(html)
    logo = re.search(r"var LOGO='([^']+)';", html).group(1)
    html = re.sub(r"<script\b[^>]*\bsrc=[^>]*>\s*</script>", "", html, flags=re.I)
    html = re.sub(r"<title>.*?</title>", "<title>Daruv · Предпросмотр · тестовые данные</title>", html, count=1)
    # Enforce offline operation before any production markup is parsed.
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'+POLICY+'">', 1)
    adapter = ADAPTER.replace("__LOGO__", json.dumps(logo))
    html = html.replace("</head>", "<style>"+PREVIEW_STYLE+"</style><script>"+adapter+"</script></head>", 1)
    html = html.replace("<body>", "<body>"+BANNER, 1)
    html = html.replace("</body>", "<script>window.__daruvPreviewReady();</script></body>", 1)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(html)
    return OUTPUT


if __name__ == "__main__":
    print(build_preview())
