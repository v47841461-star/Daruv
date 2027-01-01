"""
Daruv — Telegram Mini App сервер на стандартной библиотеке Python.

Вкладки: Команды · Чаты · Профиль (стиль логотипа Daruv), оплата Stars и админ-панель.
API использует общее хранилище daruv_storage.py и проверяет подпись Telegram initData.
Нужен BOT_TOKEN в переменных окружения (тот же, что у бота). Порт: PORT (по умолчанию 3000).
"""

import base64
import gzip
import hashlib
import hmac
import html
import json
import logging
import math
import os
import re
import secrets
import shutil
import signal
import sqlite3
import sys
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

import daruv_acquisition as acquisition
import daruv_auto
import daruv_config
import daruv_downloads
import daruv_history
import daruv_partners as partners
import daruv_preferences as prefs
import daruv_retention as retention
from daruv_access import access_key, migrate_access
from daruv_commands import SHARE_TITLES, valid_user_text
from daruv_commands import render as render_tool
from daruv_rules import RULES_TEXT
from daruv_storage import (
    StorageError,
    commit_music_upload,
    connect_database,
    create_backup,
    delete_music_upload,
    is_backup_filename,
    list_backups,
    music_metadata,
    prepare_storage,
    resolve_storage_paths,
    storage_lock,
    storage_status,
)
from miniappdaruv import (
    DICE_WEBP,
    FONT_CSS,
    HUG_COVER,
    HUG_MP4,
    LOGO_DATA,
    MASCOT_WEBP,
    MINI_APP_HTML,
    PARTNERS_HTML,
    PROPS_WEBP,
    VERSION,
)

HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "3000"))
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
BOT_USERNAME: str = os.getenv("BOT_USERNAME", "daruv_bot").strip().lstrip("@")
if not re.fullmatch(r"[A-Za-z0-9_]{1,32}", BOT_USERNAME):
    BOT_USERNAME = "daruv_bot"
MINIAPP_URL: str = os.getenv("MINIAPP_URL", os.getenv("PUBLIC_BASE_URL", "")).strip()
_TELEGRAM_FAILURES = (
    OSError,
    HTTPException,
    ValueError,
    LookupError,
    TypeError,
    RuntimeError,
    AttributeError,
)
STORAGE = resolve_storage_paths(project_dir=Path(__file__).resolve().parent)
DB_PATH: str = str(STORAGE.db_path)
BACKUP_DIR: str = str(STORAGE.backup_dir)
daruv_config.require_owner(BOT_USERNAME)
ADMIN_ID: int = daruv_config.admin_id()

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | daruv_miniapp | %(message)s")
logger = logging.getLogger("daruv_miniapp")
prepare_storage(STORAGE, allow_create=False)

def _bot_links(page):
    return page.replace("https://t.me/daruv_bot", "https://t.me/" + BOT_USERNAME).replace(
        "ME?.bot || 'daruv_bot'", "ME?.bot || '" + BOT_USERNAME + "'"
    )


HTML_BYTES: bytes = _bot_links(prefs.render_style_examples(MINI_APP_HTML)).encode("utf-8")
PARTNER_BYTES = _bot_links(PARTNERS_HTML).encode("utf-8")
HTML_GZIP = gzip.compress(HTML_BYTES, compresslevel=6, mtime=0)
PARTNER_GZIP = gzip.compress(PARTNER_BYTES, compresslevel=6, mtime=0)
LOGO_PNG = base64.b64decode(LOGO_DATA.split(",", 1)[1])


# Static pages can follow the OS without JavaScript. The interactive sharing
# page also honors Daruv's explicit choice without loading Telegram's SDK.
_DARK_PALETTE = """
 color-scheme:dark;--page:#09090c;--ink:#fcf9fc;--copy:#d8d2dd;--muted:#c9bfce;--accent:#ff9ec7;
 --focus:#ffc1db;--error:#ff94aa;--success:#72dfb8;--logo-shadow:0 0 3px #ffffff42;
 --wash:radial-gradient(ellipse 23rem 24rem at 12% 1%,#db477422,transparent 76%),
        radial-gradient(ellipse 23rem 23rem at 105% 91%,#745bd522,transparent 80%);
 --edge:#ffffff20;--solid:#19191e;
 --card:linear-gradient(135deg,#ffffff15,#ffffff0b 56%,#ffffff0e);
 --shine:inset 0 1px 0 #ffffff1a,inset 0 -1px 1px #ffffff08,0 20px 55px #0004,0 2px 5px #0002;
 --soft:linear-gradient(145deg,#ff8ebc1c,#bc9ce611);
 --button:linear-gradient(165deg,#ffa6ca,#ff87b8);--button-ink:#310e20;--button-edge:#ffffff1c;
 --button-shadow:inset 0 1px #ffffff65,0 7px 21px #e6558c1a;--ghost:#ffffff0e;
 --ghost-ink:#f9f5fa;--ghost-edge:#ffffff1e;--ghost-shadow:inset 0 1px #ffffff0f,0 2px 6px #0001
"""
_PUBLIC_HEAD = """<!doctype html><html lang="ru"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#09090c" media="(prefers-color-scheme: dark)">
<meta name="theme-color" content="#fff3f8" media="(prefers-color-scheme: light)">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="/logo.png">
<style>
/*__FONT__*/
:root{
 color-scheme:light;--page:#fff3f8;--ink:#211b2a;--copy:#554e5e;--muted:#605369;--accent:#a9275e;
 --focus:#782c9b;--error:#a32641;--success:#09724c;--logo-shadow:0 5px 9px #5b334226;
 --wash:radial-gradient(ellipse 25rem 25rem at 16% 6%,#ffd9e99e,transparent 75%),
        radial-gradient(ellipse 23rem 23rem at 92% 91%,#dedfff96,transparent 80%),linear-gradient(150deg,#fff3f8,#f2f5ff);
 --edge:#ffffffed;--solid:#fff;--card:linear-gradient(137deg,#ffffffc9,#ffffff82 58%,#ffffffac);
 --shine:inset 0 2px 1px #fff,inset 0 -1px 1px #ffffff72,0 19px 50px #57344c13,0 2px 5px #57344c05;
 --soft:linear-gradient(145deg,#ffe6f1b8,#f4eefbf0);
 --button:linear-gradient(165deg,#d02a71,#c72468);--button-ink:white;--button-edge:#ab19531a;
 --button-shadow:inset 0 1px #ffffff48,0 7px 18px #ce286f26;--ghost:#ffffffb8;
 --ghost-ink:#332c3d;--ghost-edge:#4a284412;--ghost-shadow:inset 0 1px white,0 2px 6px #4a284408;
 background:var(--page);color:var(--ink);
 font:500 16px/1.5 Manrope,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;-webkit-font-smoothing:antialiased}
:root[data-theme=dark]{/*__DARK__*/}
@media(prefers-color-scheme:dark){:root:not([data-theme]){/*__DARK__*/}}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
[hidden]{display:none!important}
body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;overflow-wrap:anywhere;
 padding:calc(22px + env(safe-area-inset-top,0px)) max(14px,env(safe-area-inset-right,0px)) calc(24px + env(safe-area-inset-bottom,0px)) max(14px,env(safe-area-inset-left,0px));
 background:var(--wash)}
main{width:min(100%,27rem);min-width:0;animation:arrive .45s cubic-bezier(.18,.83,.22,1)}
header{display:flex;align-items:center;gap:11px;margin:0 5px 17px}
header img{border-radius:50%;filter:drop-shadow(var(--logo-shadow))}
header b{font-size:23px;font-weight:800;letter-spacing:-1.1px}
header span{margin-left:auto;color:var(--accent);font-size:13px;font-weight:750;text-align:right}
article{padding:clamp(19px,5.7vw,28px);border-radius:32px;border:1px solid var(--edge);
 background:var(--card);
 -webkit-backdrop-filter:blur(26px) saturate(140%);backdrop-filter:blur(26px) saturate(140%);
 box-shadow:var(--shine)}
h1,p{margin:0}
h1{font-size:clamp(26px,7.2vw,34px);line-height:1.12;font-weight:800;letter-spacing:-.05em;text-wrap:balance}
p{color:var(--copy);margin-top:14px;line-height:1.5;font-size:15px}
p b{color:var(--ink);font-weight:800}
code{color:var(--accent);font:650 .98em ui-monospace,monospace}
a{color:var(--accent);text-underline-offset:3px}
.example{display:grid;gap:7px;margin:18px 0;padding:15px 17px;border:1px solid var(--edge);
 border-radius:20px;background:var(--soft);box-shadow:inset 0 1px 5px #41204905}
.example span{font-weight:750}
.actions{display:grid;gap:10px;margin-top:21px}
.btn{display:flex;align-items:center;justify-content:center;width:100%;min-height:52px;padding:13px 15px;border:1px solid var(--button-edge);
 background:var(--button);box-shadow:var(--button-shadow);
 color:var(--button-ink);border-radius:18px;text-decoration:none;font:inherit;font-size:15px;font-weight:800;line-height:1.28;text-align:center;
 cursor:pointer;touch-action:manipulation;transition:transform .14s,filter .2s}
.btn.secondary{color:var(--ghost-ink);background:var(--ghost);border-color:var(--ghost-edge);box-shadow:var(--ghost-shadow);font-weight:700}
.btn:focus-visible,a:focus-visible{outline:3px solid var(--focus);outline-offset:3px}
.btn:active:not(:disabled){transform:scale(.97)}
.btn:disabled{opacity:.75;cursor:wait}
@media(hover:hover){.btn:hover{filter:brightness(.96)}}
@keyframes arrive{from{opacity:0;transform:translateY(12px) scale(.98)}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
@media(prefers-reduced-transparency:reduce){article{background:var(--solid);-webkit-backdrop-filter:none;backdrop-filter:none}}
</style>""".replace("/*__FONT__*/", FONT_CSS).replace("/*__DARK__*/", _DARK_PALETTE)
_BRAND = """<header><img src="/logo.png" width="48" height="48" alt=""><b>Daruv</b>"""


def access_page() -> bytes:
    bot_url = "https://t.me/" + html.escape(BOT_USERNAME, quote=True) + "?start=connect"
    return (
        _PUBLIC_HEAD
        + "<title>Как начать · Daruv</title></head><body><main>"
        + _BRAND
        + f"""
<span>Telegram</span></header>
<article>
<h1>Команды прямо в чате</h1>
<p>Подели счёт, исправь раскладку или поставь личное напоминание.</p>
<div class="example">
<code>.split 1500 4</code>
<span>С каждого по 375 ₽</span>
</div>
<p>В боте нажми «Запустить» или отправь <code>/start</code>. Daruv покажет, как выбрать чаты и настроить запись истории.</p>
<div class="actions"><a class="btn" href="{bot_url}">Открыть бота в Telegram</a>
<a class="btn secondary" href="/?tab=commands">Посмотреть команды без входа</a>
<a class="btn secondary" href="/rules">Что сохраняется</a></div>
</article></main></body></html>"""
    ).encode("utf-8")


def rules_page() -> bytes:
    notice = RULES_TEXT.replace("\n\n", "</p><p>").replace("\n", "<br>")
    return (
        _PUBLIC_HEAD
        + "<title>Данные и доступ · Daruv</title></head><body><main>"
        + _BRAND
        + f"""</header><article><h1>Данные и доступ</h1>
<p>{notice}</p>
<div class="actions">
<a class="btn" href="https://t.me/{BOT_USERNAME}?start=privacy">Управлять записью в Telegram</a>
<a class="btn secondary" href="/access">Как начать</a>
</div></article></main></body></html>"""
    ).encode("utf-8")


PRANK_CLOSED_HTML = (
    _PUBLIC_HEAD
    + "<title>Ссылка недоступна · Daruv</title></head><body><main>"
    + _BRAND
    + """
</header><article><h1>Эта ссылка закрыта</h1>
<p>Одноразовая ссылка действует 24 часа. Если хочешь поделиться фото или геопозицией, попроси собеседника прислать новую.</p>
<div class="actions"><a class="btn" href="https://t.me/__BOT_USERNAME__">Открыть Daruv в Telegram</a></div>
</article></main></body></html>"""
).encode("utf-8")


SHARE_PAGE_HTML = (
    _PUBLIC_HEAD
    + """
<script>
(function(){
  const scheme=window.matchMedia?.('(prefers-color-scheme: dark)');
  function applyTheme(){
    let saved;
    try{saved=localStorage.getItem('daruv:theme')}catch{}
    const dark=saved==='dark'||(saved!=='light'&&scheme?.matches);
    document.documentElement.dataset.theme=dark?'dark':'light';
    document.querySelectorAll('meta[name="theme-color"]').forEach(m=>m.content=dark?'#09090c':'#fff3f8');
  }
  applyTheme();
  if(scheme?.addEventListener)scheme.addEventListener('change',applyTheme);
  else scheme?.addListener?.(applyTheme);
  window.addEventListener('storage',e=>{if(!e.key||e.key==='daruv:theme')applyTheme()});
})();
</script>
<meta property="og:site_name" content="Daruv"><meta property="og:title" content="__OG_TITLE__">
<meta property="og:description" content="__OG_DESC__"><meta property="og:image" content="__OG_IMAGE__">
<title>__OG_TITLE__</title>
<style>
.recipient,.coords{display:grid;gap:2px;padding:13px 16px;margin:16px 0;border:1px solid var(--edge);
 background:var(--soft);border-radius:20px}
small,.recipient span,.coords span{color:var(--muted);font-size:14px}
.recipient b{font-size:19px;font-weight:800;letter-spacing:-.02em}
.status{font-size:14px;color:var(--muted)}
.status.error{color:var(--error)}
.status.ok{color:var(--success)}
.preview{display:block;width:100%;max-height:39vh;max-height:39dvh;object-fit:contain;border-radius:20px;background:#211b2a;margin-top:16px}
#feed.mirror{transform:scaleX(-1)}
#switch-camera{gap:5px}
.coords b{font-variant-numeric:tabular-nums;font-size:18px}
.coords a{display:block;padding:10px 0 3px;font-size:15px}
.row{display:flex;gap:10px}
.row .btn{flex:1 1 0;padding:11px 8px;font-size:15px;min-height:46px}
article[data-stage=live] #intro,article[data-stage=preview] #intro,article[data-stage=sending] #intro{display:none}
article[data-stage=success] .actions{display:none}
</style></head><body><main>"""
    + _BRAND
    + """
<span>Одноразовый запрос</span></header>
<article id="card">
<h1 id="title">Поделиться в Telegram</h1>
<div class="recipient"><span>Получатель</span><b><bdi>__RECIPIENT__</bdi></b><small>ID __RECIPIENT_ID__</small></div>
<noscript>Чтобы проверить данные и подтвердить отправку, включи JavaScript в браузере.</noscript>
<p id="intro"></p>
<video id="feed" class="preview" autoplay playsinline muted aria-label="Изображение камеры" hidden></video>
<img id="photo" class="preview" alt="Предпросмотр снимка" hidden>
<div id="geo-preview" class="coords" hidden>
<span>Твои координаты</span><b id="coordinates"></b><span id="accuracy"></span>
<a id="map" target="_blank" rel="noopener noreferrer">Проверить на Google Картах
<svg aria-hidden="true" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor"
 stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 13 13 3M5 3h8v8"/></svg></a>
</div>
<p id="status" class="status" role="status" aria-live="polite"></p>
<div class="actions">
<button class="btn" id="start" type="button" hidden>Открыть камеру</button>
<button class="btn" id="capture" type="button" hidden>Сделать снимок</button>
<button class="btn" id="send" type="button" hidden>Отправить фото</button>
<div class="row" id="options" hidden>
<button class="btn secondary" id="switch-camera" type="button" aria-label="Сменить камеру" hidden>
<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
<path d="M3 10A9 9 0 0 1 18 5l3 3m0-6v6h-6M21 14a9 9 0 0 1-15 5l-3-3m0 6v-6h6"/></svg>Камера</button>
<button class="btn secondary" id="retry" type="button" hidden>Переснять</button>
<button class="btn secondary" id="cancel" type="button" hidden>Отмена</button>
</div>
</div>
</article></main>
<script>
(function(){
'use strict';
const token='__TOKEN__', kind='__KIND__', locationRequest=kind==='geo';
const $=id=>document.getElementById(id);
let stream=null, photo=null, previewUrl=null, coords=null, stage='initial', generation=0, sendTimer;
let camera='user';
function status(text, style=''){
  $('status').textContent=text;
  $('status').className='status '+style;
}
function stopCamera(){
  if(stream)stream.getTracks().forEach(track=>track.stop());
  stream=null;
  $('feed').srcObject=null;
  $('feed').hidden=true;
}
function discard(){
  coords=photo=null;
  if(previewUrl)URL.revokeObjectURL(previewUrl);
  previewUrl=null;
  $('photo').removeAttribute('src');
  $('map').removeAttribute('href');
  $('coordinates').textContent=$('accuracy').textContent='';
  $('photo').hidden=$('geo-preview').hidden=true;
}
function state(next){
  stage=next;
  $('card').dataset.stage=stage;
  $('start').hidden=stage!=='initial';
  $('capture').hidden=stage!=='live';
  $('capture').disabled=false;
  $('switch-camera').hidden=true;
  $('switch-camera').disabled=false;
  $('send').hidden=!['preview','sending'].includes(stage);
  $('retry').hidden=stage!=='preview';
  $('options').hidden=$('cancel').hidden=!['opening','live','preview'].includes(stage);
  $('send').textContent=stage==='sending'?'Отправляю…':locationRequest?'Отправить геопозицию':'Отправить фото';
  clearTimeout(sendTimer);
  $('send').disabled=true;
  // A double tap on the capture button must never confirm a transfer.
  if(stage==='preview')sendTimer=setTimeout(()=>{$('send').disabled=false},450);
}
function reset(){
  generation++;
  stopCamera();
  discard();
  state('initial');
  status('Ничего не отправлено.');
}
function errorText(error){
  if(error?.name==='NotAllowedError'||error?.code===1)return 'Доступ запрещён. Проверь разрешения браузера и попробуй снова.';
  if(error?.code===3)return 'За 20 секунд не удалось определить координаты. Попробуй ещё раз.';
  return locationRequest?'Геопозиция недоступна. Открой ссылку в браузере и разреши доступ.':
                         'Не удалось открыть камеру. Открой ссылку в браузере и разреши доступ.';
}
function fail(run,error){
  if(run!==generation)return;
  reset();status(errorText(error),'error');
}
function preview(){
  state('preview');
  status('Проверь получателя и данные. Отправка только по кнопке ниже.');
  $('options').scrollIntoView({block:'nearest'});
}
async function startPhoto(run, requested=camera){
  try{
    status('Разреши доступ к камере для предпросмотра.');
    const input=await navigator.mediaDevices.getUserMedia({
      video:{facingMode:{ideal:requested},width:{ideal:960},height:{ideal:1280}}, audio:false
    });
    if(run!==generation){input.getTracks().forEach(track=>track.stop());return}
    stream=input;
    const track=stream.getVideoTracks()[0];
    camera=track.getSettings?.().facingMode||requested;
    track.addEventListener('ended',()=>{
      if(run===generation&&stream===input)fail(run,Error());
    },{once:true});
    const video=$('feed');
    video.classList.toggle('mirror',camera==='user');
    video.srcObject=stream;video.hidden=false;
    await video.play();
    if(run!==generation)return;
    state('live');
    status(camera===requested?'Выбери кадр. Сначала ты увидишь снимок.':'Другая камера недоступна. Можно сделать снимок на эту.');
    $('options').scrollIntoView({block:'nearest'});
    // Enumerate only after the person has chosen to open the camera.
    if(camera===requested&&navigator.mediaDevices.getSupportedConstraints?.().facingMode){
      try{
        const devices=await navigator.mediaDevices.enumerateDevices();
        if(run===generation&&stage==='live'&&devices.filter(d=>d.kind==='videoinput').length>1){
          $('switch-camera').hidden=false;
          $('switch-camera').setAttribute('aria-label',camera==='user'?'Включить основную камеру':'Включить фронтальную камеру');
        }
      }catch{}
    }
  }catch(error){fail(run,error)}
}
function switchCamera(){
  if(stage!=='live'||$('switch-camera').hidden||$('capture').disabled)return;
  const run=++generation;
  // iOS requires releasing the current lens before requesting the next.
  stopCamera();state('opening');
  startPhoto(run,camera==='user'?'environment':'user');
}
async function capture(){
  if(stage!=='live'||$('capture').disabled)return;
  const run=generation;
  $('capture').disabled=$('switch-camera').disabled=true;
  try{
    const video=$('feed');
    if(!video.videoWidth||!video.videoHeight)throw Error();
    const scale=Math.min(1,1280/Math.max(video.videoWidth,video.videoHeight));
    const canvas=document.createElement('canvas');
    canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
    const ctx=canvas.getContext('2d');
    if(camera==='user'){ctx.translate(canvas.width,0);ctx.scale(-1,1)}
    ctx.drawImage(video,0,0,canvas.width,canvas.height);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.88));
    if(run!==generation)return;
    if(!blob||blob.size>3*1024*1024)throw Error();
    stopCamera();
    photo=blob;previewUrl=URL.createObjectURL(blob);
    $('photo').src=previewUrl;$('photo').hidden=false;
    preview();
  }catch(error){
    if(run!==generation)return;
    $('capture').disabled=$('switch-camera').disabled=false;
    status('Снимок не готов. Попробуй ещё раз.','error');
  }
}
function startLocation(run){
  status('Определяю координаты для предпросмотра.');
  try{
    navigator.geolocation.getCurrentPosition(pos=>{
      if(run!==generation)return;
      const point=pos.coords;
      coords={lat:point.latitude,lon:point.longitude,accuracy:point.accuracy};
      $('coordinates').textContent=coords.lat.toFixed(6)+', '+coords.lon.toFixed(6);
      $('accuracy').textContent=coords.accuracy>0?'Точность около '+Math.ceil(coords.accuracy)+' м':'Точность не определена';
      $('map').href='https://maps.google.com/?q='+encodeURIComponent(coords.lat+','+coords.lon);
      $('geo-preview').hidden=false;
      preview();
    },error=>fail(run,error),{enableHighAccuracy:true,timeout:20000,maximumAge:0});
  }catch(error){fail(run,error)}
}
function start(){
  if(!['initial','preview'].includes(stage))return;
  const run=++generation;
  stopCamera();discard();state('opening');
  if(locationRequest)startLocation(run);else startPhoto(run);
}
async function send(){
  if(stage!=='preview'||$('send').disabled||(locationRequest?!coords:!photo))return;
  state('sending');status('Отправляю в Telegram…');
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),60000);
  try{
    const result=await fetch('/api/share/'+kind+'/'+encodeURIComponent(token),{
      method:'POST',cache:'no-store',credentials:'omit',signal:controller.signal,
      headers:{'Content-Type':locationRequest?'application/json':'image/jpeg'},
      body:locationRequest?JSON.stringify(coords):photo
    });
    if([403,410].includes(result.status)){
      discard();state('closed');$('title').textContent='Ссылка закрыта';
      $('intro').textContent='Попроси собеседника прислать новую ссылку.';
      status('Срок действия истёк или ссылка уже использована.','error');return
    }
    const outcome=await result.json();
    if(outcome.error==='delivery_unknown'){
      discard();state('closed');$('title').textContent='Проверь отправку';
      $('intro').textContent='Telegram не подтвердил доставку вовремя. Получатель уже мог получить данные.';
      status('Чтобы не отправить их дважды, мы закрыли ссылку. Уточни у собеседника, всё ли дошло.','error');return
    }
    if(!result.ok||!outcome.ok)throw Error();
    discard();state('success');
    $('title').textContent=locationRequest?'Геопозиция отправлена':'Фото отправлено';
    $('intro').textContent='Эту ссылку больше нельзя использовать.';
    status('Готово. Можно закрыть страницу.','ok');
  }catch(error){
    state('preview');
    status('Не удалось подтвердить отправку. Проверь связь и попробуй ещё раз.','error');
  }finally{clearTimeout(timer)}
}
$('start').addEventListener('click',start);
$('retry').addEventListener('click',start);
$('capture').addEventListener('click',capture);
$('switch-camera').addEventListener('click',switchCamera);
$('send').addEventListener('click',send);
$('cancel').addEventListener('click',()=>{reset();$('start').focus()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&['live','preview','opening'].includes(stage))reset()});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&(stream||stage==='opening'))reset()});
window.addEventListener('pagehide',()=>{if(['live','preview','opening'].includes(stage))reset()});
$('title').textContent=locationRequest?'Поделиться геопозицией':'Поделиться фото';
$('intro').textContent=locationRequest?
  'Сначала проверь свои координаты. Получатель увидит точку на карте только после нажатия «Отправить геопозицию».':
  'Сначала посмотри снимок. Получатель увидит его только после нажатия «Отправить фото».';
if(locationRequest){$('start').textContent='Определить геопозицию';$('retry').textContent='Обновить'}
state('initial');
status('Можно отменить до отправки.');
})();
</script></body></html>
"""
)


# ============================================================================
# АВТОРИЗАЦИЯ TELEGRAM, БАЗА И ПРОКСИ ФАЙЛОВ
# ============================================================================


_AUTH_LIFETIME = 86400


def validate_init_data(init_data: str, max_age: int = _AUTH_LIFETIME) -> dict | None:
    """Authenticate a signed Telegram launch. Never accept untrusted user JSON."""
    if not BOT_TOKEN or not isinstance(init_data, str) or not init_data or len(init_data) > 16_384:
        return None
    try:
        fields = parse_qsl(
            init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=32, errors="strict"
        )
        pairs = dict(fields)
        if len(fields) != len(pairs):
            return None
        got_hash = pairs.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got_hash):
            return None
        issued = int(pairs.get("auth_date", "0"))
        if not -60 <= time.time() - issued < max_age:
            return None
        user = json.loads(pairs.get("user", "{}"))
        if not isinstance(user, dict) or type(user.get("id")) is not int or not 0 < user["id"] < 2**63:
            return None
        for field in ("first_name", "last_name", "username", "photo_url"):
            value = user.get(field)
            if value is not None:
                if not isinstance(value, str):
                    return None
                value.encode("utf-8")  # Reject lone surrogates before JSON output or database writes.
        user["_expires"] = issued + max_age
        return user
    except (TypeError, ValueError, RecursionError):
        return None


class MediaSessions:
    """Short-lived, opaque capabilities for HTML media tags without X-Init.

    Never put Telegram's initData (which can authorize purchases or admin
    actions) in a browser URL. Multiple tabs may share the same user's token,
    but it cannot authorize JSON, admin or write requests. Like temporary
    downloads, tokens are scoped to this server process and reset on restart.
    """

    def __init__(self, capacity: int = 16_384):
        self._capacity = capacity
        self._sessions: OrderedDict[str, tuple[int, int]] = OrderedDict()
        self._latest: dict[int, str] = {}
        self._lock = threading.Lock()

    def issue(self, uid: int, *, valid_until: int | None = None) -> tuple[str, int]:
        now = int(time.time())
        expires = min(now + 3600, valid_until) if valid_until is not None else now + 3600
        with self._lock:
            current = self._latest.get(uid)
            if current:
                old_expiry = self._sessions[current][1]
                # Refresh near expiry without ever sharing a token that lasts
                # longer than the signed launch requesting it.
                if old_expiry == expires or now + 3300 < old_expiry <= expires:
                    return current, old_expiry
            while self._sessions and (
                len(self._sessions) >= self._capacity or next(iter(self._sessions.values()))[1] <= now
            ):
                old, (owner, _) = self._sessions.popitem(last=False)
                if self._latest.get(owner) == old:
                    del self._latest[owner]
            token = secrets.token_urlsafe(32)
            self._sessions[token] = (uid, expires)
            self._latest[uid] = token
            return token, expires

    def resolve(self, token: str) -> int | None:
        with self._lock:
            session = self._sessions.get(token)
            return session[0] if session and session[1] > time.time() else None


_MEDIA_SESSIONS = MediaSessions()
_MEDIA_ROUTES = frozenset(("/api/avatar", "/api/file", "/api/music"))


def db_connect() -> sqlite3.Connection:
    return connect_database(STORAGE, allow_create=False, timeout=4)


def tg_send_photo_bytes(chat_id: int, data: bytes, caption: str) -> None:
    """Отправляет JPEG в ЛС владельца, не сохраняя фотографию на сервере."""
    boundary = "----DaruvPrank" + secrets.token_hex(16)
    parts = []

    def field(name: str, value: str) -> bytes:
        return (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n').encode()

    parts.append(field("chat_id", str(chat_id)))
    parts.append(field("caption", caption[:900]))
    parts.append(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="photo"; filename="daruv-prank.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n".encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    body = b"".join(parts)
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urlopen(req, timeout=45) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram sendPhoto failed")


with closing(db_connect()) as _promo_conn:
    partners.init(_promo_conn)
    migrate_access(_promo_conn)
_promo_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="partner-notice")
_promo_capacity = threading.BoundedSemaphore(64)


def _promo_notify(dest, text):
    try:
        tg_send_message(dest, text, preview=False)
    except _TELEGRAM_FAILURES:
        logger.warning("Не удалось доставить уведомление партнёрки")


def _queue_promo_notice(dest, text):
    """Never grow an unbounded queue if the Telegram API is slow."""
    if not _promo_capacity.acquire(blocking=False):
        return _promo_notify(dest, text)
    try:
        work = _promo_workers.submit(_promo_notify, dest, text)
    except RuntimeError:
        _promo_capacity.release()
        return _promo_notify(dest, text)
    work.add_done_callback(lambda _: _promo_capacity.release())


def ensure_share_schema() -> None:
    conn = db_connect()
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS pk_share_links (
                token TEXT PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('photo','geo')),
                created_at INTEGER NOT NULL,
                used_at INTEGER NOT NULL DEFAULT 0
            )"""
        )
        prefs.ensure(conn)
        retention.setup(conn)
        acquisition.setup(conn)
        daruv_auto.init_schema(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pk_share_owner ON pk_share_links(owner_id, created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pk_share_expiry ON pk_share_links(created_at)")
        # Existing bots can upgrade without rewriting the full message table.
        indexes = (
            ("users", "idx_daruv_referrals", "referrer_id,ref_verified", " WHERE ref_verified=1"),
            ("users", "idx_daruv_joined", "created_at", ""),
            ("chat_peers", "idx_daruv_recent", "owner_id,last_ts,chat_id", ""),
            ("chat_log", "idx_daruv_removed", "owner_id,chat_id,deleted", " WHERE deleted=1"),
        )
        for table, name, columns, condition in indexes:
            fields = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if set(columns.split(",")) <= fields:
                conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({columns}){condition}")
        conn.commit()
    finally:
        conn.close()


def get_share_link(token: str):
    conn = db_connect()
    try:
        return conn.execute(
            "SELECT token, owner_id, chat_id, kind, created_at, used_at FROM pk_share_links WHERE token = ?",
            (token,),
        ).fetchone()
    finally:
        conn.close()


def set_share_link_used(token: str, value: int) -> None:
    conn = db_connect()
    try:
        conn.execute("UPDATE pk_share_links SET used_at = ? WHERE token = ?", (value, token))
        conn.commit()
    finally:
        conn.close()


def claim_share_link(token: str, kind: str) -> tuple[int | None, str | None]:
    """Atomically claims one unexpired, Plus-backed, single-use share link."""
    conn = db_connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT owner_id, kind, created_at, used_at FROM pk_share_links WHERE token = ?", (token,)
        ).fetchone()
        now = int(time.time())
        if not row or row["kind"] != kind or not 0 <= now - int(row["created_at"]) < 86400:
            conn.rollback()
            return None, "expired"
        if int(row["used_at"] or 0) != 0:
            conn.rollback()
            return None, "used"
        owner_id = int(row["owner_id"])
        if not has_plus(owner_id, conn):
            conn.rollback()
            return None, "plus"
        cur = conn.execute(
            "UPDATE pk_share_links SET used_at = -1 WHERE token = ? AND kind = ? AND used_at = 0",
            (token, kind),
        )
        if cur.rowcount != 1:
            conn.rollback()
            return None, "used"
        conn.commit()
        return owner_id, None
    finally:
        conn.close()


def tg_send_message(chat_id: int, text: str, silent: bool = False, preview: bool = True) -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not configured")
    fields = {
        "chat_id": str(chat_id),
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false" if preview else "true",
    }
    if silent:
        fields["disable_notification"] = "true"
    payload = urlencode(fields).encode("utf-8")
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    with urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram sendMessage failed")


def tg_send_location(chat_id: int, lat: float, lon: float, accuracy: float) -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not configured")
    data = {"chat_id": str(chat_id), "latitude": f"{lat:.6f}", "longitude": f"{lon:.6f}"}
    if 0 < accuracy <= 1500:
        data["horizontal_accuracy"] = f"{accuracy:.1f}"
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendLocation",
        data=urlencode(data).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    with urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram sendLocation failed")


ensure_share_schema()


def plus_state(row, uid: int) -> dict:
    until = int(row["plus_until"] or 0) if row else 0
    if uid == ADMIN_ID or until == -1:
        return {"state": "forever", "trial": False}
    left = until - int(time.time())
    if left > 0:
        # sqlite3.Row membership tests values, so check the column names explicitly.
        trial = "trial_until" in tuple(row.keys()) and row["trial_until"] == until
        return {"state": "active", "until": until, "days": -(-left // 86400), "trial": trial}
    return {"state": "none", "trial": False}


_CACHE: OrderedDict = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_BYTES = 0
_CACHE_MAX_BYTES = 32 * 1024 * 1024
_CACHE_MAX_ITEMS = 256
_MAX_TELEGRAM_FILE = 20 * 1024 * 1024


def _cache_get(key):
    global _CACHE_BYTES
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and item[0] > time.monotonic():
            _CACHE.move_to_end(key)
            return item[1]
        if item:
            _CACHE_BYTES -= _CACHE.pop(key)[2]
    return None


def _cache_put(key, value, ttl: int, size: int = 0):
    global _CACHE_BYTES
    if size > min(4_000_000, _CACHE_MAX_BYTES):
        return
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE_BYTES -= _CACHE.pop(key)[2]
        while _CACHE and (len(_CACHE) >= _CACHE_MAX_ITEMS or _CACHE_BYTES + size > _CACHE_MAX_BYTES):
            _CACHE_BYTES -= _CACHE.popitem(last=False)[1][2]
        _CACHE[key] = (time.monotonic() + ttl, value, size)
        _CACHE_BYTES += size


def tg_call(method: str, params: dict) -> dict:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}?{urlencode(params)}"
    with urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def tg_download(file_id: str):
    """Возвращает (bytes, content_type) для file_id или None."""
    cached = _cache_get(("f", file_id))
    if cached:
        return cached
    try:
        info = tg_call("getFile", {"file_id": file_id})
        if info["result"].get("file_size", 0) > _MAX_TELEGRAM_FILE:
            return None
        path = info["result"]["file_path"]
        with urlopen(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{path}", timeout=30) as resp:
            data = resp.read(_MAX_TELEGRAM_FILE + 1)
        if len(data) > _MAX_TELEGRAM_FILE:
            return None
        ext = path.rsplit(".", 1)[-1].lower()
        ctype = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "webp": "image/webp",
            "mp4": "video/mp4",
            "mov": "video/quicktime",
            "webm": "video/webm",
            "oga": "audio/ogg",
            "ogg": "audio/ogg",
            "mp3": "audio/mpeg",
            "m4a": "audio/mp4",
            "gif": "image/gif",
            "tgs": "application/x-tgsticker",
        }.get(ext, "application/octet-stream")
        result = (data, ctype)
        _cache_put(("f", file_id), result, 3600, len(data))
        return result
    except _TELEGRAM_FAILURES as exc:
        logger.info("Файл недоступен: %s", type(exc).__name__)
        return None


def avatar_for(user_id: int):
    key = ("av", user_id)
    cached = _cache_get(key)
    if cached is not None:
        return cached or None
    try:
        res = tg_call("getUserProfilePhotos", {"user_id": user_id, "limit": 1})
        photos = res["result"]["photos"]
        if not photos:
            _cache_put(key, b"", 900)
            return None
        sizes = photos[0]
        file_id = (sizes[1] if len(sizes) > 1 else sizes[0])["file_id"]
        got = tg_download(file_id)
        if got:
            _cache_put(key, got, 6 * 3600, len(got[0]))
            return got
    except _TELEGRAM_FAILURES as exc:
        logger.debug("Аватар временно недоступен (%s)", type(exc).__name__)
    _cache_put(key, b"", 30)
    return None


PLANS = {  # те же тарифы и цены по умолчанию, что в боте
    "unlimited": {"title": "Безлимит · Навсегда", "short": "Безлимит", "stars": 200},
    "30d": {"title": "Plus на 30 дней", "short": "30 дней", "stars": 50},
    "7d": {"title": "Plus на 7 дней", "short": "7 дней", "stars": 20},
}


def plan_prices(conn: sqlite3.Connection | None = None) -> dict:
    """Цены из админки бота (таблица settings), иначе значения по умолчанию."""
    if conn is None:
        with closing(db_connect()) as reader:
            return plan_prices(reader)
    prices = {k: v["stars"] for k, v in PLANS.items()}
    keys = tuple("price_" + key for key in prices)
    placeholders = ",".join("?" for _ in keys)
    for key, raw in conn.execute(f"SELECT key,value FROM settings WHERE key IN ({placeholders})", keys):
        if re.fullmatch(r"[0-9]{1,6}", str(raw)) and 0 < int(raw) <= 100_000:
            prices[key[6:]] = int(raw)
    return prices


def tg_post(method: str, payload: dict) -> dict:
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def prepare_preview(uid: int, body: dict) -> dict:
    """Prepare only for the signed-in user. Telegram asks them to pick and confirm the chat."""
    kind, text = body.get("kind"), body.get("text")
    if (set(body) != {"kind", "text"} or not isinstance(kind, str) or kind not in SHARE_TITLES
            or not isinstance(text, str) or len(text) > (100 if kind == "hug" else 2000)
            or not valid_user_text(text) or re.search(r"[\u202a-\u202e\u2066-\u2069]", text)):
        raise RequestError(400, "preview")
    title = SHARE_TITLES[kind]
    result = {
        "id": secrets.token_hex(12), "title": title,
        "reply_markup": {"inline_keyboard": [[
            {"text": "Попробовать в Daruv", "url": f"https://t.me/{BOT_USERNAME}?start=try_{kind}"}
        ]]},
    }
    if kind == "hug":
        base = _public_https_base()
        if not base:
            raise RequestError(503, "url")
        result.update(
            type="mpeg4_gif", mpeg4_url=base + "/hug.mp4", thumbnail_url=base + "/hug-cover.jpg",
            mpeg4_width=480, mpeg4_height=480, mpeg4_duration=3, caption=render_tool("hug", text), parse_mode="HTML",
        )
    else:
        # Keep the displayed roll or shuffled teams. Recomputing it would change what the user shares.
        result.update(type="article", input_message_content={
            "message_text": text, "link_preview_options": {"is_disabled": True},
        })
    _PREVIEW_WINDOW.admit(uid)
    try:
        with _limit(_PREVIEW_SLOTS):
            saved = tg_post("savePreparedInlineMessage", {
                "user_id": uid, "allow_user_chats": True, "allow_group_chats": True, "result": result,
            })
        if saved.get("ok") is not True:
            raise ValueError("telegram")
        identifier = saved["result"]["id"]
        if not isinstance(identifier, str) or not identifier or len(identifier) > 1024:
            raise ValueError("identifier")
    except _TELEGRAM_FAILURES as exc:
        logger.warning("Не удалось подготовить сообщение (%s)", type(exc).__name__)
        raise RequestError(502, "preview") from None
    return {"id": identifier}


def api_invoice(plan_key: str, *, price: int | None = None, payload: str | None = None) -> dict:
    """Счёт в Telegram Stars. Оплату принимает сам бот (тот же payload, что у кнопок в боте)."""
    plan = PLANS[plan_key]
    if price is None:
        price = plan_prices()[plan_key]
    res = tg_post(
        "createInvoiceLink",
        {
            "title": f"Daruv Plus · {plan['short']}",
            "description": f"Подписка Daruv Plus ({plan['title']}).",
            "payload": payload or f"daruv_plus:{plan_key}",
            "provider_token": "",
            "currency": "XTR",
            "prices": [{"label": plan["title"], "amount": price}],
        },
    )
    return {"link": res["result"]}


def user_dict(row) -> dict:
    return {
        "id": row["user_id"],
        "name": row["full_name"],
        "username": row["username"],
        "balance": row["balance"],
        "spent": row["stars_spent"],
        "plus": plus_state(row, row["user_id"]),
    }


def api_admin_backups() -> dict:
    return {"files": list_backups(STORAGE, limit=30), "interval_hours": 24}


def api_admin_users(query: str) -> dict:
    q = query.strip().lstrip("@")[:60]
    conn = db_connect()
    try:
        if q:
            # SQLite's default LIKE only ignores ASCII case. Treat Cyrillic
            # names equally and make literal '%' and '_' searchable.
            conn.create_function("fold", 1, lambda s: str(s or "").casefold(), deterministic=True)
            rows = conn.execute(
                "SELECT * FROM users WHERE CAST(user_id AS TEXT)=? OR instr(fold(username),?) "
                "OR instr(fold(full_name),?) ORDER BY CAST(user_id AS TEXT)=? DESC, created_at DESC LIMIT 50",
                (q, q.casefold(), q.casefold(), q),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at DESC LIMIT 50").fetchall()
        now = int(time.time())
        retention = prefs.growth(conn, now)
        stats = dict(
            conn.execute(
                """
            SELECT COUNT(*) AS users,
                   COUNT(CASE WHEN is_connected=1 THEN 1 END) AS connected,
                   COUNT(CASE WHEN plus_until=-1 OR plus_until>:now THEN 1 END) AS plus,
                   COALESCE(SUM(stars_spent),0) AS stars,
                   COUNT(CASE WHEN created_at BETWEEN :week AND :now THEN 1 END) AS new_7d,
                   COUNT(CASE WHEN trial_used=1 THEN 1 END) AS trials_started,
                   COUNT(CASE WHEN trial_until=plus_until AND plus_until>:now THEN 1 END) AS active_trials,
                   COUNT(CASE WHEN stars_spent>0 THEN 1 END) AS paid_users,
                   COUNT(CASE WHEN referrer_id IS NOT NULL AND ref_verified=1 THEN 1 END) AS referrals
            FROM users
        """,
                {"now": now, "week": now - 7 * 86400},
            ).fetchone()
        )
        stats.update(
            conn.execute("""
            SELECT COUNT(CASE WHEN stage='shop' THEN 1 END) AS shop_visitors,
                   COUNT(CASE WHEN stage='invoice' THEN 1 END) AS invoice_users
            FROM daruv_activity
        """).fetchone()
        )
    finally:
        conn.close()
    return {"users": [user_dict(r) for r in rows], "stats": stats, "growth": retention}


def api_admin_action(action: str, uid: int, value: int) -> dict:
    conn = db_connect()
    try:
        with conn:  # транзакция
            conn.execute("BEGIN IMMEDIATE")
            if action == "grant" and value in (7, 30, -1):
                conn.execute(
                    "UPDATE users SET plus_until=CASE WHEN ?=-1 OR plus_until=-1 THEN -1 "
                    "ELSE MAX(COALESCE(plus_until,0), ?) + ? END WHERE user_id=?",
                    (value, int(time.time()), value * 86400, uid),
                )
            elif action == "revoke":
                conn.execute("UPDATE users SET plus_until = 0 WHERE user_id = ?", (uid,))
            elif action in ("add", "sub") and 0 < value <= 1_000_000:
                delta = value if action == "add" else -value
                conn.execute("UPDATE users SET balance = MAX(0, balance + ?) WHERE user_id = ?", (delta, uid))
            else:
                raise ValueError("bad action")
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
            if not row:
                raise ValueError("no user")
    finally:
        conn.close()
    logger.info("Админ: %s user=%s value=%s", action, uid, value)
    return {"user": user_dict(row)}


MUSIC_MAX = 12 * 1024 * 1024
MUSIC_DIR = str(STORAGE.music_dir)


def setting_get(key: str):
    conn = db_connect()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return row["value"] if row else None


def setting_set(key: str, value) -> None:
    conn = db_connect()
    try:
        with conn:
            if value is None:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, str(value)),
                )
    finally:
        conn.close()


def sniff_audio(data: bytes):
    """Тип аудио по содержимому файла, а не по тому, что прислал браузер."""
    if data[:3] == b"ID3" or (len(data) > 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if data[4:8] == b"ftyp":
        return "audio/mp4"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:4] == b"fLaC":
        return "audio/flac"
    return None


def music_info():
    return music_metadata(STORAGE)


def music_save(data: bytes, name: str) -> dict:
    ctype = sniff_audio(data)
    if not ctype:
        raise ValueError("format")
    clean = re.sub(r"[\x00-\x1f\x7f<>]", "", name).strip()[:80] or "track"
    result = commit_music_upload(STORAGE, data, ctype, clean, int(time.time() * 1000))
    logger.info("Музыка загружена (%s, %d байт)", ctype, len(data))
    return {"name": result["name"], "v": result["v"]}


def music_delete() -> None:
    delete_music_upload(STORAGE)
    logger.info("Музыка удалена")


def home_settings(conn, uid):
    afk = conn.execute("SELECT reason FROM afk_status WHERE owner_id=?", (uid,)).fetchone()
    return {"afk": bool(afk), "afk_text": afk[0] if afk else "", "mode": daruv_auto.auto_mode(conn, uid)}


def _history_since() -> int:
    # Storage cleanup is intentionally batched. A backlog must not extend the
    # history window for avatars, attachments or a manually supplied cursor.
    return int(time.time()) - daruv_history.LOG_DAYS * daruv_history.DAY


# Queue short per-profile SQLite updates in this process. Separate workers and
# the bot remain synchronized by SQLite itself. No network I/O under this lock.
_PROFILE_WRITER = threading.Lock()


def api_me(user: dict) -> dict:
    uid = int(user["id"])
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or "Пользователь"
    with closing(db_connect()) as conn, conn:
        # Refresh the clock only for accounts with a recorded voluntary bot start.
        if uid != ADMIN_ID:
            base = plan_prices(conn)[retention.PLAN]
            with _PROFILE_WRITER:
                retention.visit(conn, uid, base)
                acquisition.mark(conn, uid, "mini")
        # Account, subscription, settings and counts belong to one snapshot.
        conn.execute("BEGIN")
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        preferences = prefs.settings(conn, uid)
        auto = home_settings(conn, uid)
        referrals = conn.execute(
            "SELECT COUNT(*) FROM users WHERE referrer_id=? AND ref_verified=1", (uid,)
        ).fetchone()[0]
        try:
            chats = conn.execute(
                "SELECT COUNT(*) FROM chat_peers p WHERE p.owner_id = ? AND EXISTS "
                "(SELECT 1 FROM chat_log l WHERE l.owner_id=p.owner_id AND l.chat_id=p.chat_id AND l.ts>=?)",
                (uid, _history_since()),
            ).fetchone()[0]
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            chats = 0
        prices = plan_prices(conn)
        offer = retention.current(conn,uid,prices[retention.PLAN]) if uid != ADMIN_ID else None
        reminder = retention.reminder_status(conn, uid, prices[retention.PLAN]) if uid != ADMIN_ID else None
        pending = retention.payment_pending(conn, uid)
        if offer:
            prices[retention.PLAN] = offer["price"]
        try:
            music = music_metadata(STORAGE, conn=conn)
        except StorageError:
            logger.warning("Некорректные настройки музыки. Загружаю профиль без трека.")
            music = None
    media_token, expires = _MEDIA_SESSIONS.issue(uid, valid_until=user.get("_expires"))
    plus = plus_state(row, uid)
    trial_eligible = bool(
        row and plus["state"] == "none" and not row["trial_used"] and not row["stars_spent"]
    )
    return {
        "id": uid,
        "name": name,
        "username": user.get("username") or (row["username"] if row else ""),
        "preferences": preferences,
        "auto": auto,
        "referrals": referrals,
        "feedback_reasons": prefs.FEEDBACK_REASONS,
        "connected": bool(row and row["is_connected"] and row["business_connection_id"]),
        "photo": user.get("photo_url") or "",
        "plus": plus,
        "trial_eligible": trial_eligible,
        "balance": int(row["balance"]) if row else 0,
        "chats": chats,
        "bot": BOT_USERNAME,
        "inline": os.getenv("DARUV_INLINE_ACTIVE") == "1",
        "prices": prices,
        "return_offer": offer,
        "return_reminder": reminder,
        "payment_pending": pending,
        "paid_total": int(row["stars_spent"]) if row else 0,
        "admin": uid == ADMIN_ID,
        "media_token": media_token,
        "media_expires": expires,
        "music": {"name": music["name"], "v": music["v"]} if music else None,
    }


def has_plus(uid: int, conn: sqlite3.Connection | None = None) -> bool:
    if conn is None:
        with closing(db_connect()) as reader:
            return has_plus(uid, reader)
    row = conn.execute("SELECT plus_until FROM users WHERE user_id = ?", (uid,)).fetchone()
    return plus_state(row, uid)["state"] != "none"


def _history_params(before: str | None, limit: int, max_limit: int, offset: int) -> dict:
    """HTTP uses keyset cursors. Telegram's native numbered buttons use offset."""
    if type(limit) is not int or not 1 <= limit <= max_limit:
        raise RequestError
    if type(offset) is not int or not 0 <= offset < 2**63 or (offset and before is not None):
        raise RequestError
    params = {"size": limit + 1, "offset": offset, "since": _history_since()}
    if before is not None:
        if not isinstance(before, str):
            raise RequestError
        match = re.fullmatch(r"([0-9]{1,19})\.(-?[0-9]{1,19})", before)
        if not match:
            raise RequestError
        params.update(stamp=_integer(match[1]), ident=_integer(match[2]))
    return params


def _next_before(rows, limit: int, timestamp: str, ident: str) -> str | None:
    # Use both keys: Telegram often delivers several messages in one second.
    if len(rows) <= limit:
        return None
    row = rows[limit - 1]
    return f"{int(row[timestamp] or 0)}.{int(row[ident])}"


def api_chats(uid: int, *, before: str | None = None, limit: int = 100, offset: int = 0) -> dict:
    params = _history_params(before, limit, 100, offset)
    params["uid"] = uid
    boundary = "AND (p.last_ts,p.chat_id)<(:stamp,:ident)" if before is not None else ""
    with closing(db_connect()) as conn, conn:
        conn.execute("BEGIN")
        if not has_plus(uid, conn):
            return {"locked": True, "chats": [], "next_before": None}
        # The join filters out empty peers before LIMIT. A peer without a
        # message can never cause pagination to stop early.
        rows = conn.execute(
            f"""
            SELECT p.chat_id,p.name,p.username,p.last_ts,substr(l.text_content,1,120) AS text_content,
                   l.content_type,l.ts,l.deleted,l.is_out,
                   (SELECT COUNT(*) FROM chat_log d
                    WHERE d.owner_id=p.owner_id AND d.chat_id=p.chat_id AND d.deleted=1 AND d.ts>=:since) AS dels
            FROM chat_peers p JOIN chat_log l ON l.rowid=(
                SELECT m.rowid FROM chat_log m WHERE m.owner_id=p.owner_id AND m.chat_id=p.chat_id AND m.ts>=:since
                ORDER BY m.ts DESC,m.message_id DESC LIMIT 1
            )
            WHERE p.owner_id=:uid {boundary}
            ORDER BY p.last_ts DESC,p.chat_id DESC LIMIT :size OFFSET :offset
            """,
            params,
        ).fetchall()
    chats = [
        {
            "id": row["chat_id"],
            "name": row["name"],
            "username": row["username"],
            "del": row["dels"],
            "last": {
                "t": row["text_content"] or "",
                "k": row["content_type"],
                "ts": row["ts"],
                "d": row["deleted"],
                "o": row["is_out"],
            },
        }
        for row in rows[:limit]
    ]
    return {"locked": False, "chats": chats, "next_before": _next_before(rows, limit, "last_ts", "chat_id")}


def api_chat(uid: int, chat_id: int, *, before: str | None = None, limit: int = 300, offset: int = 0) -> dict:
    params = _history_params(before, limit, 300, offset)
    params.update(uid=uid, chat_id=_integer(chat_id))
    boundary = "AND (ts,message_id)<(:stamp,:ident)" if before is not None else ""
    with closing(db_connect()) as conn, conn:
        conn.execute("BEGIN")
        if not has_plus(uid, conn):
            raise PermissionError
        rows = conn.execute(
            f"""
            SELECT message_id, is_out, content_type, text_content,
                   (deleted=1 AND COALESCE(file_id,'')<>'') AS hf, ts, deleted, edited
            FROM chat_log WHERE owner_id=:uid AND chat_id=:chat_id AND ts>=:since {boundary}
            ORDER BY ts DESC, message_id DESC LIMIT :size OFFSET :offset
            """,
            params,
        ).fetchall()
    msgs = [
        {
            "id": r["message_id"],
            "o": r["is_out"],
            "k": r["content_type"],
            "t": r["text_content"] or "",
            "f": r["hf"],
            "ts": r["ts"],
            "d": r["deleted"],
            "e": r["edited"],
        }
        for r in reversed(rows[:limit])
    ]
    return {"messages": msgs, "next_before": _next_before(rows, limit, "ts", "message_id")}


# ============================================================================
# HTTP-СЕРВЕР
# ============================================================================


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """Bound live sockets and worker threads, including stalled requests."""

    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128
    max_workers = 48

    def __init__(self, *args, **kwargs):
        self._capacity = threading.BoundedSemaphore(self.max_workers)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._capacity.acquire(blocking=False):
            try:
                request.settimeout(0.1)
                request.sendall(
                    b"HTTP/1.0 503 Service Unavailable\r\nRetry-After: 2\r\n"
                    b"Connection: close\r\nContent-Length: 0\r\n\r\n"
                )
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            request.settimeout(15)
            super().process_request(request, client_address)
        except Exception:
            self._capacity.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._capacity.release()


class RequestError(Exception):
    def __init__(self, status=400, reason="bad_request", *, retry_after: int | None = None):
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.retry_after = retry_after


def _history_peer(uid: int, cid: int):
    with closing(db_connect()) as conn, conn:
        conn.execute("BEGIN")
        if not has_plus(uid, conn):
            raise RequestError(403, "plus")
        row = conn.execute(
            "SELECT username,name FROM chat_peers p WHERE p.owner_id=? AND p.chat_id=? AND EXISTS "
            "(SELECT 1 FROM chat_log l WHERE l.owner_id=p.owner_id AND l.chat_id=p.chat_id AND l.ts>=?)",
            (uid, cid, _history_since()),
        ).fetchone()
        if not row:
            raise RequestError(404, "not_found")
        return row


def _history_file(uid: int, cid: int, mid: int) -> str:
    with closing(db_connect()) as conn, conn:
        conn.execute("BEGIN")
        if not has_plus(uid, conn):
            raise RequestError(403, "plus")
        row = conn.execute(
            "SELECT file_id FROM chat_log WHERE owner_id=? AND chat_id=? AND message_id=? AND deleted=1 AND ts>=?",
            (uid, cid, mid, _history_since()),
        ).fetchone()
        if not row or not row["file_id"]:
            raise RequestError(404, "not_found")
        return row["file_id"]


def _unique_fields(pairs):
    """Don't let duplicate parameters choose a different id, amount or flag."""
    values = dict(pairs)
    if len(values) != len(pairs):
        raise RequestError
    return values


class _RequestWindow:
    """Small bounded per-account quota for requests that contact Telegram."""

    def __init__(self, maximum: int, seconds: int, capacity: int = 8192):
        self._maximum = maximum
        self._seconds = seconds
        self._capacity = capacity
        self._recent: OrderedDict[int, deque] = OrderedDict()
        self._lock = threading.Lock()

    def admit(self, uid: int) -> None:
        with self._lock:
            now = time.monotonic()
            if uid not in self._recent:
                if len(self._recent) >= self._capacity:
                    self._recent.popitem(last=False)
                self._recent[uid] = deque()
            self._recent.move_to_end(uid)
            recent = self._recent[uid]
            while recent and recent[0] <= now - self._seconds:
                recent.popleft()
            if len(recent) >= self._maximum:
                remaining = max(1, math.ceil(recent[0] + self._seconds - now))
                raise RequestError(429, "rate_limit", retry_after=remaining)
            recent.append(now)


def _integer(value) -> int:
    # Avoid truncating floats/bools or passing oversized integers to SQLite.
    if type(value) is int or (isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,19}", value)):
        number = int(value)
        if -(2**63) <= number < 2**63:
            return number
    raise RequestError


_FILE_SLOTS = threading.BoundedSemaphore(4)
_AVATAR_SLOTS = threading.BoundedSemaphore(12)
_UPLOAD_SLOTS = threading.BoundedSemaphore(4)
_BACKUP_SLOT = threading.BoundedSemaphore(1)
_PEER_SLOTS = threading.BoundedSemaphore(6)
_INVOICE_SLOTS = threading.BoundedSemaphore(4)
_INVOICE_WINDOW = _RequestWindow(12, 60)
_PREVIEW_SLOTS = threading.BoundedSemaphore(4)
_PREVIEW_WINDOW = _RequestWindow(15, 60)


@contextmanager
def _limit(slots):
    if not slots.acquire(timeout=0.5):
        raise RequestError(503, "busy")
    try:
        yield
    finally:
        slots.release()


def _byte_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Parse one byte range. End is inclusive, as required by HTTP."""
    if header is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", header, re.IGNORECASE)
    if not match or not any(match.groups()):
        return None
    a, b = match.groups()
    start = int(a) if a else max(0, size - int(b))
    end = min(int(b), size - 1) if a and b else size - 1
    return (start, end) if start <= end else None


def _public_https_base() -> str:
    return daruv_config.https_base(MINIAPP_URL)


def _log_route(raw_path: str) -> str:
    """Never include Telegram initData or one-time sharing tokens in logs."""
    path = raw_path.partition("?")[0]
    if path.startswith(("/photo/", "/geo/", "/prank/", "/dl-file/", "/api/share/", "/api/prank/")):
        return "/<private>"
    return path if re.fullmatch(r"/[A-Za-z0-9./_-]{0,100}", path) else "/<unknown>"


class DaruvMiniAppHandler(BaseHTTPRequestHandler):
    server_version = "Daruv"
    sys_version = ""

    def _headers(self, code: int, size: int, ctype: str, extra: dict | None, cache: str) -> None:
        self.send_response(code)
        headers = {
            "Content-Type": ctype,
            "Content-Length": str(size),
            "Cache-Control": cache,
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        }
        if self.path.startswith("/api/"):
            headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if self.path.startswith(("/photo/", "/geo/", "/api/")):
            headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        if code in (429, 503):
            headers["Retry-After"] = str(self._retry_after or 3)
        for k, v in {**headers, **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self._sent_headers = True

    def _send(
        self, code: int, body: bytes, ctype: str, extra: dict | None = None, cache: str = "no-store"
    ) -> None:
        self._headers(code, len(body), ctype, extra, cache)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _page(self, raw: bytes, compressed: bytes) -> None:
        # Only the two public, immutable page bodies can be pre-compressed.
        accepted = self.headers.get("Accept-Encoding", "").lower().split(",")
        use_gzip = any(item.strip() == "gzip" for item in accepted)
        headers = {"Vary": "Accept-Encoding"}
        if use_gzip:
            headers["Content-Encoding"] = "gzip"
        self._send(200, compressed if use_gzip else raw, "text/html; charset=utf-8", headers)

    def _json(self, obj, code: int = 200) -> None:
        self._send(
            code,
            json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _binary(self, data: bytes, ctype: str, cache: str, *, extra: dict | None = None) -> None:
        rng = self.headers.get("Range")
        size = len(data)
        span = _byte_range(rng, size)
        headers = {"Accept-Ranges": "bytes", **(extra or {})}
        if span is None:
            return self._send(416, b"", ctype, {**headers, "Content-Range": f"bytes */{size}"})
        start, end = span
        if rng:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._send(206 if rng else 200, memoryview(data)[start : end + 1], ctype, headers, cache)

    def _music(self):
        # Open while holding the catalog lock. Keep only the file descriptor
        # during transfer so a slow client never blocks uploads or backups.
        with storage_lock(STORAGE):
            info = music_info()
            if not info or not re.fullmatch(r"audio/[A-Za-z0-9.+-]+", str(info["type"])):
                raise RequestError(404, "not_found")
            try:
                source = info["path"].open("rb")
            except FileNotFoundError:
                raise RequestError(404, "not_found") from None
        with source:
            size = os.fstat(source.fileno()).st_size
            rng = self.headers.get("Range")
            span = _byte_range(rng, size)
            ctype = info["type"]
            if span is None:
                return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
            start, end = span
            headers = {"Accept-Ranges": "bytes"}
            if rng:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            remaining = end - start + 1
            self._headers(206 if rng else 200, remaining, ctype, headers, "private, max-age=3600")
            if self.command == "HEAD":
                return
            source.seek(start)
            while remaining > 0:
                block = source.read(min(remaining, 128 * 1024))
                if not block:
                    self.close_connection = True
                    break
                self.wfile.write(block)
                remaining -= len(block)

    def _archive(self, name):
        if not is_backup_filename(name):
            raise RequestError(400, "bad_name")
        path = Path(BACKUP_DIR) / name
        if not path.is_file() or path.is_symlink():
            raise RequestError(404, "not_found")
        try:
            source = path.open("rb")
        except FileNotFoundError:
            raise RequestError(404, "not_found") from None
        with source:
            ctype = "application/zip" if name.endswith(".zip") else "application/octet-stream"
            self._headers(
                200,
                os.fstat(source.fileno()).st_size,
                ctype,
                {"Content-Disposition": f'attachment; filename="{name}"'},
                "private, no-store",
            )
            if self.command != "HEAD":
                shutil.copyfileobj(source, self.wfile, 128 * 1024)

    def _auth(self, path: str, query: dict) -> dict | None:
        launches = self.headers.get_all("X-Init")
        if launches is not None:
            return validate_init_data(launches[0]) if len(launches) == 1 else None
        if self.command in ("GET", "HEAD") and path in _MEDIA_ROUTES:
            uid = _MEDIA_SESSIONS.resolve(query.get("a", ""))
            if uid is not None:
                return {"id": uid}
        return None

    def _body(self, maximum: int, ctype: str | None = None) -> bytes:
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get("Transfer-Encoding") is not None
            or len(lengths) != 1
            or not re.fullmatch(r"[0-9]{1,12}", lengths[0])
        ):
            raise RequestError
        size = int(lengths[0])
        if size < 1:
            raise RequestError
        if size > maximum:
            raise RequestError(413, "too_big")
        if len(self.headers.get_all("Content-Type", [])) > 1 or (
            ctype and self.headers.get_content_type() != ctype
        ):
            raise RequestError(415, "format")
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise RequestError
        return raw

    def _json_body(self) -> dict:
        try:
            body = json.loads(
                self._body(4096, "application/json").decode("utf-8"), object_pairs_hook=_unique_fields
            )
            if not isinstance(body, dict):
                raise RequestError
            # Reject lone surrogate escapes, NaN and Infinity before writing SQLite.
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            return body
        except (ValueError, RecursionError):
            raise RequestError from None

    def _dispatch(self):
        self._sent_headers = False
        self._retry_after = None
        try:
            try:
                url = urlsplit(self.path)
                fields = parse_qsl(url.query, keep_blank_values=True, max_num_fields=40, errors="strict")
                query = _unique_fields(fields) if url.path.startswith("/api/") else dict(fields)
            except ValueError:
                raise RequestError from None
            if self.command == "POST":
                return self._post(url.path, query)
            return self._get(url.path, query)
        except RequestError as exc:
            status, reason = exc.status, exc.reason
            self._retry_after = exc.retry_after
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
            return
        except (StorageError, sqlite3.OperationalError) as exc:
            logger.warning("Хранилище недоступно %s: %s", _log_route(self.path), type(exc).__name__)
            status, reason = 503, "storage"
        except Exception as exc:  # noqa: BLE001 -- never expose raw upstream errors or private requests
            logger.error("Ошибка %s %s: %s", self.command, _log_route(self.path), type(exc).__name__)
            status, reason = 500, "server"
        self.close_connection = True
        if not self._sent_headers:
            try:
                self._json({"error": reason}, status)
            except OSError:
                pass

    do_GET = do_HEAD = do_POST = _dispatch

    def _get(self, path: str, query: dict):
        if path == "/backup-file":
            return self._json({"error": "not_found"}, 404)
        if path in ("/health", "/healthz", "/ping"):
            return self._json({"status": "ok", "app": "daruv", "version": VERSION})
        dl_match = re.fullmatch(r"/dl-file/([A-Za-z0-9_-]{43})", path)
        if dl_match:
            return daruv_downloads.serve(self, dl_match.group(1))
        if path == "/dl-file" or path.startswith("/dl-file/"):
            raise RequestError(404, "not_found")
        if re.fullmatch(r"/Daruv-[1-5]\.mp4", path):
            # Telegram.WebApp.downloadFile in Telegram Web must be able to
            # read public promotional videos across origins. No account data.
            return self._binary(
                __loader__.get_data(str(Path(__file__).with_name(path[1:]))),
                "video/mp4",
                "public, max-age=86400",
                extra={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Expose-Headers": "Content-Disposition, Content-Range",
                    "Content-Disposition": f'attachment; filename="{path[1:]}"',
                },
            )
        if path in ("/partners", "/partners/"):
            return self._page(PARTNER_BYTES, PARTNER_GZIP)
        if path == "/api/partners":
            user = self._auth(path, query)
            if not user:
                return self._json({"error": "unauthorized"}, 401)
            cursors = {}
            for key in ("clips_before", "cash_before"):
                if key in query:
                    cursor = _integer(query[key])
                    if not 0 < cursor < 2**53:
                        raise RequestError
                    cursors[key] = cursor
            with closing(db_connect()) as conn:
                dashboard = partners.dashboard(conn, user["id"], ADMIN_ID, **cursors)
            return self._json(dashboard)
        if path in ("/access", "/rules"):
            return self._send(
                200, access_page() if path == "/access" else rules_page(), "text/html; charset=utf-8"
            )
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")

        if path == "/hug.mp4":
            return self._binary(HUG_MP4, "video/mp4", "public, max-age=86400")
        if path == "/hug-cover.jpg":
            return self._binary(HUG_COVER, "image/jpeg", "public, max-age=86400")
        if path == "/props.webp":
            return self._binary(PROPS_WEBP, "image/webp", "public, max-age=86400")
        if path == "/mascot.webp":
            return self._binary(MASCOT_WEBP, "image/webp", "public, max-age=86400")
        if path == "/dice.webp":
            return self._binary(DICE_WEBP, "image/webp", "public, max-age=86400")
        if path == "/logo.png":
            # Настоящая картинка (не data:URI) нужна для og:image — чтобы в превью
            # ссылки Telegram показывал логотип и название "daruv" вместо голого домена.
            return self._binary(LOGO_PNG, "image/png", "public, max-age=86400")

        # Страницы .photo и .geo доступны только по одноразовому непредсказуемому токену.
        share_match = re.fullmatch(r"/(photo|geo)/([A-Za-z0-9_-]{10,64})", path)
        if share_match:
            kind, token = share_match.group(1), share_match.group(2)
            share = get_share_link(token)
            now = int(time.time())
            active = bool(
                share
                and share["kind"] == kind
                and int(share["used_at"] or 0) == 0
                and 0 <= now - int(share["created_at"]) < 86400
                and has_plus(int(share["owner_id"]))
            )
            if not active:
                closed = PRANK_CLOSED_HTML.replace(
                    b"__BOT_USERNAME__", BOT_USERNAME.encode("ascii", "ignore")
                )
                return self._send(410, closed, "text/html; charset=utf-8")
            og_base = _public_https_base()
            og_title = "Геопозиция · daruv" if kind == "geo" else "Фото · daruv"
            og_desc = (
                "Открой, чтобы посмотреть запрос на геопозицию"
                if kind == "geo"
                else "Открой, чтобы посмотреть запрос на фото"
            )
            with closing(db_connect()) as conn:
                owner = conn.execute(
                    "SELECT username,full_name FROM users WHERE user_id=?", (share["owner_id"],)
                ).fetchone()
            recipient = (
                "@" + owner["username"]
                if owner and owner["username"]
                else owner["full_name"]
                if owner and owner["full_name"]
                else "Пользователь"
            )
            recipient = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", recipient)[:80]
            page = (
                SHARE_PAGE_HTML.replace("__TOKEN__", token)
                .replace("__KIND__", kind)
                .replace("__BOT_USERNAME__", html.escape(BOT_USERNAME))
                .replace("__OG_TITLE__", html.escape(og_title, quote=True))
                .replace("__OG_DESC__", html.escape(og_desc, quote=True))
                .replace("__OG_IMAGE__", html.escape(og_base + "/logo.png", quote=True))
                .replace("__RECIPIENT_ID__", str(int(share["owner_id"])))
                .replace("__RECIPIENT__", html.escape(recipient))
            )
            policy = (
                "camera=(self), geolocation=(), microphone=()"
                if kind == "photo"
                else "camera=(), geolocation=(self), microphone=()"
            )
            return self._send(
                200,
                page.encode("utf-8"),
                "text/html; charset=utf-8",
                {
                    "Content-Security-Policy": (
                        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
                        "style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; "
                        "img-src 'self' blob:; media-src 'self' blob:; font-src data:"
                    ),
                    "X-Frame-Options": "DENY",
                    "Permissions-Policy": policy,
                },
            )

        # Старые ссылки .prank закрыты: актуальные ссылки имеют тип /photo/ или /geo/.
        if path in ("/photo", "/geo") or path.startswith(("/prank", "/photo/", "/geo/")):
            closed = PRANK_CLOSED_HTML.replace(b"__BOT_USERNAME__", BOT_USERNAME.encode("ascii", "ignore"))
            return self._send(410, closed, "text/html; charset=utf-8")

        if path.startswith("/api/"):
            user = self._auth(path, query)
            if not user:
                return self._json({"error": "unauthorized"}, 401)
            uid = int(user["id"])
            if uid != ADMIN_ID and setting_get(access_key(uid)) is None:
                if path == "/api/me":
                    # The verified Telegram identity opened the public portion.
                    # Never start a discount here: the price is not visible yet.
                    with closing(db_connect()) as conn, _PROFILE_WRITER:
                        retention.visit(conn, uid, plan_prices(conn)[retention.PLAN], present=False)
                        acquisition.mark(conn, uid, "mini")
                    return self._json({"access_required": True})
                return self._json({"error": "access_required"}, 403)
            if path.startswith("/api/admin/"):
                if uid != ADMIN_ID:
                    return self._json({"error": "forbidden"}, 403)
                if path == "/api/admin/users":
                    return self._json(api_admin_users(query.get("q", "")))
                if path == "/api/admin/backups":
                    return self._json(api_admin_backups())
                if path == "/api/admin/storage":
                    return self._json(storage_status(STORAGE))
                if path == "/api/admin/backup":
                    return self._archive(query.get("name", ""))
                return self._json({"error": "not_found"}, 404)
            if path == "/api/auto":
                with closing(db_connect()) as conn:
                    return self._json(home_settings(conn, uid))
            if path == "/api/me":
                return self._json(api_me(user))
            if path == "/api/peer":
                cid = _integer(query.get("id"))
                peer = _history_peer(uid, cid)
                result = {"name": peer["name"], "username": peer["username"], "bio": ""}
                details = _cache_get(("peer-info", uid, cid))
                if details is None:
                    try:
                        with _limit(_PEER_SLOTS):
                            info = tg_call("getChat", {"chat_id": cid}).get("result", {})
                        details = {
                            "bio": info.get("bio", ""),
                            "username": info.get("username") or peer["username"],
                        }
                        _cache_put(("peer-info", uid, cid), details, 300)
                    except _TELEGRAM_FAILURES:
                        details = {}
                        _cache_put(("peer-info", uid, cid), details, 30)
                    _history_peer(uid, cid)
                return self._json({**result, **details})
            if path == "/api/chats":
                return self._json(
                    api_chats(uid, before=query.get("before"), limit=_integer(query.get("limit", 100)))
                )
            if path == "/api/chat":
                try:
                    return self._json(
                        api_chat(
                            uid,
                            _integer(query.get("id")),
                            before=query.get("before"),
                            limit=_integer(query.get("limit", 300)),
                        )
                    )
                except PermissionError:
                    return self._json({"error": "plus"}, 403)
            if path == "/api/music":
                return self._music()
            if path == "/api/avatar":
                cid = _integer(query.get("id"))
                _history_peer(uid, cid)
                with _limit(_AVATAR_SLOTS):
                    got = avatar_for(cid)
                    if not got:
                        raise RequestError(404, "not_found")
                    _history_peer(uid, cid)
                    return self._binary(got[0], got[1], "private, no-store")
            if path == "/api/file":
                cid, mid = _integer(query.get("c")), _integer(query.get("m"))
                file_id = _history_file(uid, cid, mid)
                with _limit(_FILE_SLOTS):
                    got = tg_download(file_id)
                    # History may have been cleared or access revoked while
                    # Telegram was preparing a large attachment.
                    if not got or _history_file(uid, cid, mid) != file_id:
                        raise RequestError(404, "not_found")
                    return self._binary(got[0], got[1], "private, no-store")
            return self._json({"error": "not_found"}, 404)

        # Never turn expired file links, typos or private file paths into a
        # successful HTML response. Preserve a configured Mini App base path.
        mount = urlsplit(_public_https_base()).path.rstrip("/")
        if path in ("/", "/index.html", "/app", "/app/", "/miniapp", "/miniapp/") or (
            mount and path.rstrip("/") == mount
        ):
            return self._page(HTML_BYTES, HTML_GZIP)
        raise RequestError(404, "not_found")

    def _receive_share(self, kind: str, token: str):
        if not BOT_TOKEN:
            raise RequestError(503, "server")
        if kind == "photo":
            photo = self._body(3 * 1024 * 1024, "image/jpeg")
            if not photo.startswith(b"\xff\xd8\xff") or not photo.endswith(b"\xff\xd9"):
                raise RequestError(400, "format")
        else:
            payload = self._json_body()
            try:
                values = (payload.get("lat"), payload.get("lon"), payload.get("accuracy", 0))
                if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
                    raise ValueError
                lat, lon, accuracy = values
                if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= accuracy <= 100000):
                    raise ValueError
            except (ValueError, OverflowError):
                raise RequestError(400, "bad_location") from None
        owner_id, error = claim_share_link(token, kind)
        if error:
            raise RequestError(403 if error == "plus" else 410, error)
        try:
            if kind == "photo":
                tg_send_photo_bytes(owner_id, photo, "📸 Фото получено")
            else:
                tg_send_location(owner_id, lat, lon, accuracy)
        except _TELEGRAM_FAILURES as exc:
            logger.warning("Не удалось доставить %s (%s)", kind, type(exc).__name__)
            # An explicit Telegram rejection can be retried with consent.
            # When the connection breaks *after* sending, delivery is unknown.
            # Do not open a second opportunity to send the same private data.
            rejected = isinstance(exc, RuntimeError) or (
                isinstance(exc, HTTPError) and 400 <= exc.code < 500 and exc.code != 408
            )
            if not rejected:
                raise RequestError(502, "delivery_unknown") from None
            set_share_link_used(token, 0)
            raise RequestError(502, "delivery") from None
        set_share_link_used(token, int(time.time()))
        if kind == "geo":
            # Delivery already succeeded. A missing optional caption must never
            # reopen the link or trigger a second transmission of the location.
            maps_url = f"https://maps.google.com/?q={lat:.6f},{lon:.6f}"
            acc = f" · ±{round(accuracy)} м" if accuracy else ""
            try:
                tg_send_message(
                    owner_id,
                    f'📍 <b>Геопозиция получена</b>{acc}\n<a href="{maps_url}">Открыть на карте</a>',
                    silent=True,
                    preview=False,
                )
            except _TELEGRAM_FAILURES as exc:
                logger.warning("Метка отправлена, но подпись недоступна (%s)", type(exc).__name__)
        return self._json({"ok": True})

    def _post(self, path: str, query: dict):
        if not path.startswith("/api/"):
            return self._send(405, b"", "text/plain", {"Allow": "GET, HEAD"})
        match = re.fullmatch(r"/api/share/(photo|geo)/([A-Za-z0-9_-]{10,64})", path)
        if match:
            with _limit(_UPLOAD_SLOTS):
                return self._receive_share(*match.groups())
        # Old prank pages are closed. Compatibility creation below directs
        # users to the consent-based /photo page instead of issuing dead URLs.
        if path.startswith("/api/prank/submit/"):
            raise RequestError(410, "expired")
        # Для действий Mini App принимаем подпись только из Telegram initData.
        user = self._auth(path, query)
        if not user:
            return self._json({"error": "unauthorized"}, 401)
        uid = int(user["id"])
        if path == "/api/partners":
            data = self._json_body()
            with closing(db_connect()) as conn:
                try:
                    dest, notice = partners.act(conn, user, ADMIN_ID, data)
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 403 if str(exc) == "forbidden" else 400)
                dashboard = partners.dashboard(conn, uid, ADMIN_ID)
            _queue_promo_notice(dest, notice)
            return self._json(dashboard)
        if uid != ADMIN_ID and setting_get(access_key(uid)) is None:
            return self._json({"error": "access_required"}, 403)
        if path.startswith("/api/admin/") and uid != ADMIN_ID:
            raise RequestError(403, "forbidden")
        if path == "/api/admin/music":
            self.connection.settimeout(90)
            with _limit(_UPLOAD_SLOTS):
                data = self._body(MUSIC_MAX)
                try:
                    return self._json(music_save(data, query.get("name", "")))
                except ValueError:
                    raise RequestError(400, "format") from None
        body = self._json_body()
        if path == "/api/admin/backup/create":
            with _limit(_BACKUP_SLOT):
                backup_path = create_backup(STORAGE, force=True)
            if backup_path is None:
                return self._json({"error": "backup_failed"}, 500)
            return self._json({"name": backup_path.name})
        if path in ("/api/share/create", "/api/prank/create"):
            if not has_plus(uid):
                return self._json({"error": "plus"}, 403)
            kind = "photo" if path == "/api/prank/create" else body.get("kind")
            if kind not in ("photo", "geo"):
                return self._json({"error": "kind"}, 400)
            base_url = _public_https_base()
            if not base_url:
                return self._json({"error": "url"}, 503)
            now = int(time.time())
            token = secrets.token_urlsafe(24)
            conn = db_connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                count, oldest = conn.execute(
                    "SELECT COUNT(*),MIN(created_at) FROM pk_share_links WHERE owner_id = ? AND created_at > ?",
                    (uid, now - 600),
                ).fetchone()
                if int(count) >= 20:
                    conn.rollback()
                    raise RequestError(429, "rate_limit", retry_after=max(1, oldest + 600 - now))
                conn.execute(
                    "INSERT INTO pk_share_links (token, owner_id, chat_id, kind, created_at, used_at) VALUES (?, ?, ?, ?, ?, 0)",
                    (token, uid, uid, kind, now),
                )
                conn.execute("DELETE FROM pk_share_links WHERE created_at < ?", (now - 30 * 86400,))
                conn.commit()
            finally:
                conn.close()
            return self._json({"ok": True, "url": base_url + f"/{kind}/" + token, "expires_in": 86400})

        if path == "/api/auto":
            if body.get("section") != "home" or not isinstance(body.get("text"), str):
                raise RequestError
            with closing(db_connect()) as conn:
                try:
                    daruv_auto.save_delayed_reply(conn, uid, body["text"], body.get("delay_minutes"))
                except ValueError:
                    raise RequestError from None
                if body["text"].strip():
                    acquisition.mark(conn, uid, "configured")
                return self._json(home_settings(conn, uid))
        if path == "/api/bonus/redeem":
            if body:
                return self._json({"error": "bad_request"}, 400)
            with closing(db_connect()) as conn:
                status = prefs.redeem_discovery_day(conn, uid, int(time.time()))
            if status == "start_required":
                return self._json({"error": status}, 404)
            return self._json({"status": status})
        if path == "/api/preferences":
            key, value = body.get("key"), body.get("value")
            if not (
                (key in ("style", "outgoing_style") and isinstance(value, str))
                or (key in ("sound", "history") and type(value) is bool)
            ):
                raise RequestError
            with closing(db_connect()) as conn:
                try:
                    saved = prefs.save(conn, uid, key, value)
                    if key == "outgoing_style" and value != "natural":
                        acquisition.mark(conn, uid, "configured")
                    return self._json(saved)
                except ValueError:
                    return self._json({"error": "bad_request"}, 400)
        if path == "/api/feedback":
            try:
                with closing(db_connect()) as conn:
                    prefs.save_feedback(conn, uid, body.get("reason"))
            except ValueError:
                return self._json({"error": "reason"}, 400)
            return self._json({"ok": True})
        if path == "/api/shop/open":
            with closing(db_connect()) as conn:
                prefs.record(conn, uid, "shop")
            return self._json({"ok": True})
        if path == "/api/prepare":
            return self._json(prepare_preview(uid, body))
        if path == "/api/invoice":
            plan = body.get("plan")
            if not isinstance(plan, str) or plan not in PLANS:
                return self._json({"error": "plan"}, 400)
            with closing(db_connect()) as conn:
                row = conn.execute("SELECT plus_until FROM users WHERE user_id=?", (uid,)).fetchone()
                if plus_state(row, uid)["state"] == "forever":
                    raise RequestError(409, "forever")
                if row is None:
                    raise RequestError(404, "start_required")
                _INVOICE_WINDOW.admit(uid)
                if retention.payment_pending(conn, uid):
                    raise RequestError(409, "payment_pending")
                price = plan_prices(conn)[plan]
                offer = retention.touch(conn, uid, price) if plan == retention.PLAN else None
                if offer:
                    price = offer["price"]
                if "expected_price" in body and (type(body["expected_price"]) is not int or body["expected_price"] != price):
                    raise RequestError(409, "price_changed")
                prefs.record(conn, uid, "invoice")
            try:
                with _limit(_INVOICE_SLOTS):
                    if offer:
                        invoice = api_invoice(plan, price=price, payload=retention.payload(uid, offer))
                    else:
                        invoice = api_invoice(plan, price=price)
            except _TELEGRAM_FAILURES as exc:
                logger.warning("Не удалось получить счёт Telegram (%s)", type(exc).__name__)
                raise RequestError(502, "invoice") from None
            return self._json(invoice)
        if path == "/api/admin/action":
            if uid != ADMIN_ID:
                return self._json({"error": "forbidden"}, 403)
            try:
                return self._json(
                    api_admin_action(
                        str(body.get("action")), _integer(body.get("user_id")), _integer(body.get("value", 0))
                    )
                )
            except (ValueError, TypeError):
                return self._json({"error": "bad_request"}, 400)
        if path == "/api/admin/music/delete":
            if uid != ADMIN_ID:
                return self._json({"error": "forbidden"}, 403)
            music_delete()
            return self._json({"ok": True})
        return self._json({"error": "not_found"}, 404)

    def log_message(self, fmt: str, *args) -> None:
        pass


def _bind_server_with_retry(host: str, port: int, attempts: int = 8) -> ReusableThreadingHTTPServer:
    if not BOT_TOKEN:
        raise RuntimeError("Задай BOT_TOKEN в переменных окружения перед запуском Mini App.")
    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return ReusableThreadingHTTPServer((host, port), DaruvMiniAppHandler)
        except OSError as exc:
            last_err = exc
            logger.warning("Порт %s занят (попытка %s/%s), жду...", port, attempt, attempts)
            time.sleep(0.6)
    assert last_err is not None
    raise last_err


def start_background_server(host: str = HOST, port: int = PORT) -> ReusableThreadingHTTPServer:
    """Запускает Mini App сервер в фоновом потоке рядом с ботом."""
    server = _bind_server_with_retry(host, port)
    threading.Thread(target=server.serve_forever, name="daruv-miniapp-http", daemon=True).start()
    logger.info("Daruv Mini App запущен на http://%s:%s", host, server.server_port)
    return server


def run_server() -> None:
    server = _bind_server_with_retry(HOST, PORT)

    def _stop(signum, _frame) -> None:
        sys.exit(0)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("daruv 💕 Mini App запущен на http://%s:%s", HOST, PORT)
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server()
