

var tg=window.Telegram&&window.Telegram.WebApp,INIT=(tg&&tg.initData)||'',ME=null,TAB='home',FILT='base',CHATS=null;
try{INIT=INIT||sessionStorage.getItem('daruv-init')||'';sessionStorage.removeItem('daruv-init');
document.getElementById('promo').addEventListener('click',()=>{if(INIT)sessionStorage.setItem('daruv-init',INIT)})}catch{}
/* Catalog entries: category, syntax, aliases, description, complete examples, Plus. */
var G={tools:'Инструменты',txt:'Текст',fun:'Игры и шутки',mod:'Управление чатом',dl:'Загрузки',auto:'Автоответы',privacy:'История и приватность',fx:'Пранки'};
var GI={mod:'chat',dl:'download',auto:'bolt',privacy:'shield',tools:'sliders',txt:'type',fun:'heart',fx:'sparkles'};
var C=/*__TOOLS__*/[];
const searchHints=/*__SEARCH_HINTS__*/{};
var ICONS={
film:'<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M7 3v18M17 3v18M3 9h4m-4 6h4m10-6h4m-4 6h4M7 12h10"/>',
play:'<path d="M7 4 20 12 7 20Z" fill="currentColor"/>',pause:'<path d="M8 5v14m8-14v14" stroke-width="4"/>',
percent:'<circle cx="7" cy="7" r="3"/><circle cx="17" cy="17" r="3"/><path d="M4 20 20 4"/>',
autoTheme:'<circle cx="12" cy="12" r="9"/><path fill="currentColor" stroke="none" d="M12 3a9 9 0 0 1 0 18Z"/>',
sun:'<circle cx="12" cy="12" r="4.25"/><path d="M12 1.5V4m0 16v2.5M1.5 12H4m16 0h2.5M4.6 4.6l1.8 1.8m11.2 11.2 1.8 1.8M4.6 19.4l1.8-1.8M17.6 6.4l1.8-1.8"/>',
moon:'<path d="M20.9 14.5a9.2 9.2 0 0 1-11.5-11.4 9.3 9.3 0 1 0 11.5 11.4Z" fill="currentColor" fill-opacity=".24"/><path d="M17 2.5v5M14.5 5h5"/>',
refresh:'<path d="M20 10A8 8 0 1 0 20 15M20 4v6h-6"/>',
dice:'<rect x="3" y="3" width="18" height="18" rx="5"/><path d="M7 7h.1m4.9 5h.1m4.9 5h.1M7 17h.1M17 7h.1" stroke-width="3"/>',
info:'<circle cx="12" cy="12" r="9.25"/><path d="M12 11v5m0-9v.4"/>',
bill:'<path d="M5 21V3l3 1.6L12 3l4 1.6L19 3v18l-3-1.5-4 1.5-4-1.5Z"/><path d="M9 9h6m-6 4h4"/>',
brain:'<path d="M12 7a4 4 0 0 0-8-1q-5 4 0 9a4.5 4.5 0 0 0 8 4 4.5 4.5 0 0 0 8-4q5-5 0-9a4 4 0 0 0-8 1v12M4 6q4 0 4 3m12-3q-4 0-4 3M4 15q1-2 3-2m13 2q-1-2-3-2"/>',
mute:'<path d="M18 10V8a6 6 0 0 0-9.6-4.8M6.3 6.2C5 10 6 12 3 16h13M10 20c1 1 3 1 4 0M3 3l18 18"/>',
bell:'<path d="M18 8a6 6 0 0 0-12 0c0 3-1 6-3 8h18c-2-2-3-5-3-8M10 20c1 1 3 1 4 0"/>',
stop:'<circle cx="12" cy="12" r="9"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
chat:'<path d="M21 11.5a8.6 8.6 0 0 1-12.5 7.6L3 21l1.9-5.5A8.6 8.6 0 1 1 21 11.5Z"/><path d="M8 10h8M8 14h5"/>',
download:'<path d="M12 3v11m-4-4 4 4 4-4M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
bolt:'<path d="m13 2-9 12h7l-1 8 10-13h-7l1-7Z"/>',
shield:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
sliders:'<path d="M4 6h7m4 0h5M4 12h3m4 0h9M4 18h10m4 0h2"/><circle cx="13" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
type:'<path d="M4 5V3h16v2M12 3v18M8 21h8"/>',
heart:'<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>',
sparkles:'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3ZM20 2v4m-2-2h4"/>',
copy:'<rect x="8" y="8" width="12" height="12" rx="3"/><path d="M4 15V6a2 2 0 0 1 2-2h9"/>',
grid:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
lock:'<rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v2"/>',
back:'<path d="m14 6-6 6 6 6"/>',next:'<path d="m9 6 6 6-6 6"/>',
search:'<circle cx="10.8" cy="10.8" r="7.3"/><path d="m16.1 16.1 4.5 4.5"/>',
music:'<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
storage:'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/>',
users:'<circle cx="9" cy="7" r="3"/><path d="M3 21v-2a6 6 0 0 1 12 0v2M16 4a3 3 0 0 1 0 6M18 15a5 5 0 0 1 3 4v2"/>',
check:'<path d="m5 12 4 4L19 6"/>',
support:'<path d="M4 13v-2a8 8 0 0 1 16 0v2M4 12H3v7h4v-7H4Zm16 0h1v7h-4v-7h3ZM17 19v1a2 2 0 0 1-2 2h-3"/>',
external:'<path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
signal:'<path d="M3 7a14 14 0 0 1 18 0M6 11a9 9 0 0 1 12 0M9 15a4.5 4.5 0 0 1 6 0"/><circle cx="12" cy="19" r=".7"/>',
star:'<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9L12 3Z"/>',
link:'<path d="m10 13 4-4M8 16l-1 1a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m2 10a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-1 1"/>',
clock:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>'
};
function icon(name,size){return '<svg width="'+(size||18)+'" height="'+(size||18)+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(ICONS[name]||ICONS.grid)+'</svg>'}

function $(i){return document.getElementById(i)}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function hap(t){try{tg.HapticFeedback.impactOccurred(t||'light')}catch(e){}}
function toast(m){var t=$('toast');t.textContent=m;t.classList.toggle('low',$('view').classList.contains('on')||$('adm').classList.contains('on'));t.classList.add('on');clearTimeout(toast.h);toast.h=setTimeout(function(){t.classList.remove('on')},2200)}
function execCopy(text){var done=false,s=document.createElement('span');function onCopy(ev){if(ev.clipboardData){ev.clipboardData.setData('text/plain',text);ev.preventDefault();done=true}}s.textContent=text;s.style.cssText='position:fixed;left:0;top:0;opacity:.01;white-space:pre;-webkit-user-select:text;user-select:text';document.body.appendChild(s);document.addEventListener('copy',onCopy);try{var r=document.createRange();r.selectNodeContents(s);var sel=getSelection();sel.removeAllRanges();sel.addRange(r);document.execCommand('copy');sel.removeAllRanges()}catch(x){}document.removeEventListener('copy',onCopy);s.remove();return done}
function manualCopy(text){sheet('<h3>Скопируй текст</h3><div class="mut">Зажми текст и выбери «Скопировать»</div><div class="manual"><label class="sr-only" for="mtx">Текст для копирования</label><textarea id="mtx" readonly>'+esc(text)+'</textarea></div><button class="btn w ghost" data-close="1">Закрыть</button>')}
var SHEET_FOCUS=null;
function releaseVideo(){
 const v=$('hug-video');
 if(v){v.onerror=null;v.pause();v.removeAttribute('src');v.load()}
}
function sheet(h){releaseVideo();if(!$('ov').firstChild)SHEET_FOCUS=document.activeElement;$('ov').innerHTML='<div class="ov" data-bg="1"><section class="sheet glass" role="dialog" aria-modal="true" aria-label="Daruv" tabindex="-1">'+h+'</section></div>';['shell','tabs','view','adm','mus'].forEach(function(k){$(k).inert=true});document.body.style.overflow='hidden';$('ov').querySelector('.sheet').focus({preventScroll:true});syncBack()}
function closeSheet(){releaseVideo();$('ov').innerHTML='';['shell','tabs','view','adm','mus'].forEach(function(k){$(k).inert=false});$('shell').inert=$('view').classList.contains('on')||$('adm').classList.contains('on');$('tabs').inert=$('shell').inert;$('mus').inert=$('shell').inert;document.body.style.overflow='';if(SHEET_FOCUS&&SHEET_FOCUS.isConnected)SHEET_FOCUS.focus({preventScroll:true});SHEET_FOCUS=null;syncBack()}
async function post(path,body){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),20000);
 try{
  const r=await fetch(path,{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/json'},body:JSON.stringify(body),signal:controller.signal});
  const data=await r.json();
  if(!r.ok)throw {...data,status:r.status};
  return data
 }finally{clearTimeout(timer)}
}
async function api(path){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);
 try{const r=await fetch(path,{headers:{'X-Init':INIT},signal:controller.signal});if(!r.ok)throw r.status;return await r.json()}
 finally{clearTimeout(timer)}
}
function au(){return '&a='+encodeURIComponent(ME?.media_token||'')}
function hue(s){var h=0;s=String(s);for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))%360;return h}
function avatar(name,id,src){var h=hue(id||name),l=(Array.from(String(name).replace(/[@]/g,'').trim())[0]||'?').toUpperCase();return '<div class="av" style="background:linear-gradient(145deg,hsl('+h+',24%,40%),hsl('+(h+28)%360+',28%,22%))"><span>'+esc(l)+'</span>'+(src?'<img decoding="async" loading="lazy" src="'+esc(src)+'" alt="" onerror="this.remove()">':'')+'</div>'}
function countText(n){var a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'команда':a>=2&&a<=4&&(b<12||b>14)?'команды':'команд')}
function daysText(n){var a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'день':a>=2&&a<=4&&(b<12||b>14)?'дня':'дней')}
function empty(ic,title,text,extra){return '<div class="empty glass"><div class="big">'+icon(ic,26)+'</div><h3>'+esc(title)+'</h3><p>'+esc(text)+'</p>'+(extra||'')+'</div>'}

/* Availability filtering also applies while searching; categories stay meaningful. */
function commandPreview(c){
 var cmd=c[1].split(' ')[0],specific={
 '.hug':['.обнять Я рядом','Дарув обнимает сердце. В подписи — «Я рядом»','heart'],
 '.split':['.split 1500 4 10','По 412,50 с человека · всего 1 650,00'],
 '.debt':['.debt Аня 900 | Лев 450 | Лиза 0','Лиза переводит Ане 450,00'],
 '.layout':['.layout Ghbdtn!','Привет!'],'.calc':['.calc (450+90)*3','1 620'],
 '.pick':['.pick кино | каток','Выпал каток!'],'.pct':['.pct 15 2000','Со скидкой 1 700, с наценкой 2 300'],
 '.tr':['.tr en Привет','Hello!','type'],
 '.tts':['.tts Привет!','▂▅▆▃▇▂  0:02','chat'],'.stt':['.stt','Голосовое, на которое ты ответил, появится в чате текстом','type'],
 '.time':['.time токио','Местные дата и время в Токио','clock'],
 '.pass':['.pass','Пароль в личном чате','lock'],





 '.dl':['.dl ссылка','Получу видео или альбом из открытой публикации','download'],





 '.mute':['.mute 10m','На 10 минут новые сообщения собеседника удаляются','clock'],
 '.unmute':['.unmute','Мут снят. Собеседник снова может писать','chat'],
 '.stop':['.stop','Текущая анимация остановлена','check'],
 '.clear':['.clear 10','Запрос в личке. Подтверди удаление до 10 сообщений в течение 90 секунд','trash'],
 '.react':['.react 🔥','На новое сообщение ставится 🔥','heart'],
 '.save':['.save','Сообщение, на которое ты ответил, приходит тебе в личку с ботом','download'],


 '.antimute':['.antimute','Если твоё сообщение быстро удалят, бот попробует вернуть его один раз','shield'],
 '.export':['.export','В личку приходит файл с историей этого чата','download'],

 '.photo':['.photo','В чате появится ссылка, по которой собеседник может отправить селфи','chat'],
 '.geo':['.geo','В чате появится ссылка, по которой собеседник может поделиться геопозицией','chat'],
 '.fake':['.fake typing','Собеседник видит статус «печатает…»','chat'],
 '.dox':['.dox Саша','Появится шуточная анимация вымышленного поиска','sparkles'],
 '.snos':['.snos','Появится шуточная анимация вымышленной жалобы','sparkles'],
 '.spam':['.spam Привет!','Daruv меняет одно сообщение. Остановка: .stop','sparkles'],
 '.haha':['.haha','Запускается серия «ХАХА»','chat'],
 '.troll':['.troll','В чате появятся шуточные подколы','chat']
 };
 var v=specific[cmd]||[c[4][0],c[3],GI[c[0]]];
 return '<div class="demo-flow" aria-label="Пример"><div class="demo-request">'+esc(v[0])+'</div><div class="demo-result">'+esc(v[1])+'</div></div>'
}
function homeAutoPayload(raw){
 const text=raw.trim();return {section:'home',text,delayed:!!text,delay_minutes:Number($('home-delay').value)}
}
function homeAutoText(d){return d?.mode?.delayed?d.mode.text||'':''}
function homeAutoMarkup(d){
 const delay=d?.mode?.delay_minutes||5;
 const times=[1,2,3,5,10,15,20,30,45,60].map(n=>'<option value="'+n+'" '+(n===delay?'selected':'')+'>'+n+' мин</option>').join('');
 return '<h4>Автоответчик</h4><form id="home-auto-form"><label class="field">Ответить, если я молчу<select id="home-delay">'+times+'</select></label><label class="field">Сообщение<textarea id="home-text" maxlength="500" aria-describedby="home-hint" placeholder="Я за рулём, отвечу позже">'+esc(homeAutoText(d))+'</textarea></label><div class="chips"><button class="chip" type="button" data-template="Сейчас за рулём, отвечу, когда остановлюсь.">За рулём</button><button class="chip" type="button" data-template="Я на встрече. Вернусь чуть позже!">На встрече</button><button type="button" class="chip" data-template="">Очистить</button></div><p class="home-hint" id="home-hint">Сработает в подключённых чатах. Сохрани пустой текст, чтобы выключить ответ по таймеру.</p><button class="btn w" id="home-save" type="submit">Сохранить</button></form>'
}
Object.assign(ICONS,{
 shine:'<path d="M10 1.5c1.25 6.7 2.8 8.6 9.5 10C12.8 13 11.25 15 10 22 8.7 15 7 13 .8 11.5 7 10.1 8.7 8.2 10 1.5ZM19 1c.7 3 1.4 3.8 4.6 4.5-3.2.6-3.9 1.4-4.6 4.4-.7-3-1.5-3.8-4.5-4.4C17.5 4.8 18.3 4 19 1Z" fill="currentColor" stroke="none"/>',
 x:'<path d="m6 6 12 12M6 18 18 6"/>',
 diagonal:'<path d="m5 19 14-14M7 5h12v12"/>',
 copy:'<rect x="8" y="8" width="12.5" height="13" rx="3.5"/><path d="M4.6 15.5Q3 14.7 3 12.4V6.5Q3 3 6.5 3H13Q15 3 16 4.8"/>',
 stop:'<circle cx="12" cy="12" r="9"/><rect x="8.5" y="8.5" width="7" height="7" fill="currentColor" stroke="none" rx="1.6"/>',
 mute:'<path d="M18.5 13.5v-4a6.5 6.5 0 0 0-10-5.45M5.7 7.7Q5.5 8.5 5.5 10c0 3-1 4.5-2 6q-.6 1.5 1 1.5h12.7M10 20.5q2 2 4 0M3 3l18 18"/>',
 bell:'<path d="M18.5 9.5a6.5 6.5 0 0 0-13 0c0 3.5-1 5-2 6.5q-.6 1.5 1 1.5h15q1.6 0 1-1.5c-1-1.5-2-3-2-6.5ZM10 20.5q2 2 4 0"/>',
 photo:'<path d="M5 6.5h2l2-3h6l2 3h2q3 0 3 3V17q0 3-3 3H5q-3 0-3-3V9.5q0-3 3-3Z"/><circle cx="12" cy="13" r="4"/>',
 pin:'<path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="2.7"/>',
 bookmark:'<path d="M5 20V6q0-3 3-3h8q3 0 3 3v15l-7-5-7 5Z"/>',
 audio:'<path d="M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4"/>',
 mic:'<rect x="8.5" y="2" width="7" height="12" rx="3.5"/><path d="M5 11a7 7 0 0 0 14 0m-7 7v4"/>',
 face:'<circle cx="12" cy="12" r="9"/><path d="M9 10h.1m5.9 0h.1M8 14q4 5 8 0"/>',
 user:'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
 send:'<path d="m2 10 20-8-7 20-4-9-9-3Zm9 3L22 2"/>',
 dots:'<rect x="3" y="4" width="18" height="16" rx="6"/><path stroke-width="2.7" d="M8 12h.01M12 12h.01M16 12h.01"/>'
});
const symbols={
 '.remind':'bell','.reminders':'clock','.split':'bill','.debt':'users','.pct':'percent','.focus':'clock','.calc':'grid','.quiz':'brain','.pick':'sparkles','.meet':'clock','.layout':'type','.teams':'users','.quote':'chat','.hug':'heart','.match':'heart',
 '.mute':'mute','.unmute':'bell','.stop':'stop','.time':'clock','.pass':'lock','.dl':'download','.clear':'trash','.react':'heart',
 '.save':'bookmark','.export':'external','.photo':'photo','.geo':'pin','.tr':'type','.tts':'audio','.stt':'mic','.fake':'dots',
 '.dox':'search','.snos':'shield','.spam':'send','.haha':'face','.troll':'bolt'
};
const items=C.map((c,i)=>{
 const name=c[1].split(' ')[0],caption=searchHints.captions[name.slice(1)]||c[3];
 return {c,i,name,caption,terms:normalQuery([...c.slice(1,4),...c[4],caption,G[c[0]],searchHints.terms[name.slice(1)]||''].join(' '))};
});
// Commands pinned here store names only, never chat text or example arguments.
function favoriteKey() { return 'daruv:pins:' + (ME?.id || tg?.initDataUnsafe?.user?.id || 'guest') }
let pinned = new Set(), category = 'all';
function loadPins(){
 let saved;
 try { saved = JSON.parse(localStorage.getItem(favoriteKey())) } catch {}
 pinned = new Set(Array.isArray(saved) ? saved.filter(n=>items.some(i=>i.name===n)).slice(0,12) : []);
 renderPins()
}
function renderPins(){
 $('pinned').hidden = !pinned.size;
 $('pins').innerHTML = items.filter(it=>pinned.has(it.name)).map(({name,i,caption})=>
  '<button data-o="'+i+'"><span class="mini-symbol">'+icon(symbols[name]||'bookmark')+'</span><span><b>'+esc(name)+'</b><small>'+esc(caption)+'</small></span><span>'+icon('next')+'</span></button>').join('');
}
function pinLabel(name){return pinned.has(name)?'Убрать из избранного':'В избранное'}
function togglePin(name,button){
 if(pinned.has(name))pinned.delete(name);
 else if(pinned.size<12)pinned.add(name);
 else {toast('Уже 12 команд. Убери одну из избранного.');return}
 try {localStorage.setItem(favoriteKey(),JSON.stringify([...pinned]))} catch {toast('Избранное доступно до закрытия приложения')}
 renderPins();renderCmds();
 button.setAttribute('aria-pressed',String(pinned.has(name)));
 button.innerHTML=icon('bookmark')+pinLabel(name);hap()
}
function sheetTitle(title){
 return '<button class="close" aria-label="Закрыть" data-close>'+icon('x',22)+'</button><h3>'+esc(title)+'</h3>'
}
function botLink(arg=''){
 return 'https://t.me/'+(ME?.bot || 'daruv_bot')+(arg?'?start='+arg:'')
}
function launchTelegram(url){
 if(tg?.openTelegramLink && INIT)tg.openTelegramLink(url);
 else location.assign(url)
}
function guide(){
 const connected=ME?.connected;
 sheet(sheetTitle('Как пользоваться Daruv')+
  '<div class="steps"><section><b>Сначала попробуй здесь</b><p>Зайди в «Команды», выбери пример и нажми на него. Вставь в чат с ботом и отправь. Для расчётов, игр и текста подключение не нужно.</p></section>'+
  '<section><b>Затем добавь нужный чат</b><p>В настройках Telegram найди «Автоматизация чатов» или «Telegram для бизнеса» → «Чат-боты». Добавь @'+esc(ME?.bot||'daruv_bot')+' и разреши отвечать.</p></section>'+
  '<section><b>Пиши с точкой</b><p>Например, .layout Ghbdtn! превратится в «Привет!». В подключённом чате результат видит собеседник. Чтобы скрывать команды, разреши удалять свои сообщения.</p></section></div>'+
  '<p class="mut">Подключай чаты с согласия собеседников. Запись истории можно приостановить в профиле. Права меняются в том же разделе Telegram.</p>'+
  (ME?.trial_eligible?'<p class="mut">После первого подключения — 7 дней Plus бесплатно. Далее останутся базовые команды, списаний не будет.</p>':'')+
  '<button class="btn w" data-goto="commands">Выбрать команду</button><button class="btn ghost w" data-openbot="connect">'+(connected?'Проверить подключение':'Перейти к подключению')+'</button>');
}
function renderIdentity(){
 const status=$('guide-caption'),p=ME?.plus;
 if(ME?.access_required)status.textContent='Как подключить к чатам';
 else if(ME?.offline)status.textContent='Нет связи · повторить';
 else if(p?.trial && p.state==='active')status.textContent='Пробный Plus до '+new Date(p.until*1000).toLocaleDateString('ru',{day:'numeric',month:'long'});
 else if(ME?.connected)status.textContent='Чаты подключены';
 else if(ME?.trial_eligible)status.textContent='Подключить чаты · 7 дней Plus';
 else status.textContent='Подключить к чатам';
 const offer=liveOffer(),badge=$('premium-status');
 badge.textContent=p?.state==='forever'?'Plus ∞':p?.state==='active'?'Plus ✓':offer?'Plus · '+offer.price+' ★':'Plus';
 const plusButton=badge.closest('button');
 plusButton?.classList.toggle('has-offer',!!offer);
 plusButton?.setAttribute('aria-label',offer?'30 дней Plus за '+offer.price+' звёзд вместо '+offer.base:'Тарифы Daruv Plus');
 clearTimeout(renderIdentity.timer);
 if(offer)renderIdentity.timer=setTimeout(()=>{
  renderIdentity();renderMe();
  if($('ov').querySelector('.return-price')&&!PAYING&&!awaitingPlus)showPlans()
 },Math.min(2147483647,offer.expires*1000-Date.now()+30));
 loadPins();
}
function invite(){
 if(!ME?.id||!ME?.bot||ME.offline){sheet(sheetTitle('Пригласи друга')+'<p class="mut">Запусти Daruv в Telegram, чтобы получить личную ссылку.</p><button class="btn w" data-openbot="invite">Открыть бота</button>');return}
 const ref=botLink('ref_'+ME.id);
 sheet(sheetTitle('День Plus за друга')+
  '<p class="mut">Друг впервые запускает Daruv по твоей ссылке, проходит проверку подписок и подключает бота. Ты получаешь 24 часа Plus. Бонусы складываются.</p>'+
  '<p class="invite-total">Засчитано друзей <b>'+esc(ME.referrals||0)+'</b></p>'+
  '<button class="example" data-c="'+esc(ref)+'">'+esc(ref)+icon('copy')+'</button>'+
  '<button class="btn w" id="share-friend">Поделиться в Telegram</button>');
 $('share-friend').onclick=()=>launchTelegram('https://t.me/share/url?url='+encodeURIComponent(ref)+'&text='+encodeURIComponent('Узнай, кто кому должен после ужина, одной командой .debt. А ещё тут есть игры и 7 дней Plus при первом подключении.'))
}
const emojiQuiz=[
 ['🐺 😨 🌲 🚫','Волков бояться — в лес не ходить.'],
 ['🐟 🏊 🌊 💪','Без труда не вытащишь и рыбку из пруда.'],
 ['🐦 ✋ 🦢 ☁️','Лучше синица в руках, чем журавль в небе.'],
 ['7️⃣ 📏 1️⃣ ✂️','Семь раз отмерь, один раз отрежь.'],
 ['🎁 🐴 🦷 🚫','Дарёному коню в зубы не смотрят.'],
 ['🍎 🌳 👣','Яблоко от яблони недалеко падает.'],
 ['🕰️ 💰','Время — деньги.']
];
let lastQuiz=-1;
function quiz(){
 const index=(lastQuiz+1+Math.floor(Math.random()*(emojiQuiz.length-1)))%emojiQuiz.length;
 lastQuiz=index;
 const [question,answer]=emojiQuiz[index];
 sheet(sheetTitle('Угадай пословицу')+'<div class="riddle">'+question+'</div><button class="answer" id="answer">Показать ответ</button>'+
  '<button class="btn w" data-lab="quiz">Следующая загадка</button><button class="btn w ghost" data-c=".quiz эмодзи">Скопировать .quiz эмодзи</button>');
 $('answer').onclick=()=>{$('answer').textContent=answer;$('answer').classList.add('revealed');hap()}
}
const layoutEn="`qwertyuiop[]asdfghjkl;'zxcvbnm,./~QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?", layoutRu="ёйцукенгшщзхъфывапролджэячсмитьбю.ЁЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,";
function fixLayout(value){
 return value.replace(/\S+/g,word=>{
  if(word.includes('@')||/^(?:https?:\/\/|www\.|t\.me\/|#)/i.test(word))return word;
  const ru=(word.match(/[а-яё]/gi)||[]).length,en=(word.match(/[a-z]/gi)||[]).length;
  if(ru===en)return word;
  const [a,b]=ru>en?[layoutRu,layoutEn]:[layoutEn,layoutRu];
  return Array.from(word,ch=>a.includes(ch)?b[a.indexOf(ch)]:ch).join('')
 })
}
function inputField(key,label,value,type='text'){
 return '<label class="field">'+label+'<input class="inp" id="lab-'+key+'" type="text" inputmode="'+type+'" maxlength="'+(type==='text'?400:14)+'" value="'+esc(value)+'" autocomplete="off"></label>'
}
/*__LABS__*/
function lab(which){
 if(which==='hug')return hugLab();
 if(which==='debt')return debtLab();
 if(which==='meet')return meetLab();
 if(which==='teams')return teamsLab();
 if(which==='focus')return focusLab();
 if(which==='pct')return percentLab();
 if(which==='quiz'){quiz();return}
 const split=which==='split',pick=which==='pick';
 if(!split&&!pick&&which!=='layout')return;
 sheet(sheetTitle(split?'Разделить счёт':pick?'Случайный выбор':'Исправить раскладку')+
  '<form id="laboratory">'+(split?
    inputField('amount','Сумма счёта','1500','decimal')+'<div class="grid2">'+inputField('people','Сколько вас','4','numeric')+inputField('tip','Чаевые, %','10','decimal')+'</div>':
    pick?'<div class="die" aria-hidden="true"></div>'+inputField('options','Варианты через запятую','Пицца, суши')+'<button class="btn w" type="submit">Выбрать за меня</button>':
    inputField('text','Текст на другой раскладке','Ghbdtn!'))+'</form>'+
  labOutput(split?relatedLab('debt','Платили по-разному? Кто кому должен')+relatedLab('pct','Посчитать скидку'):pick?relatedLab('teams','Разделить на команды'):''));
 const present=presenter();
 const get=key=>$('lab-'+key).value.trim();
 function compute(randomize=false){
  if(split){
   const cents=parseCents(get('amount')),people=get('people'),tip=get('tip').replace(',','.').replace(/%$/,'')||'0';
   if(!cents||cents>999999999||!/^\d{1,3}$/.test(people)||+people<1||+people>100||!/^\d{1,3}(?:\.\d{1,2})?$/.test(tip)||+tip>100)
    return present('Сумма от 0,01 до 9 999 999,99. Укажи от 1 до 100 человек и от 0 до 100% чаевых.');
   const bp=Math.round(+tip*100),total=cents+Math.floor((cents*bp+5000)/10000);
   present(peopleCosts(total,+people)+'\nВсего '+centsLabel(total),'.split '+cents/100+' '+Number(people)+' '+Number(tip)+'%');
  }else if(pick){
   const raw=get('options');
   const options=raw.split(raw.includes('|')?/\|/:/,|\s+или\s+/i).map(x=>x.trim().replace(/\s+/g,' ')).filter(Boolean);
   if(options.length<2||options.length>48||options.some(x=>Array.from(x).length>200))return present('Добавь от 2 до 48 вариантов через запятую. Каждый до 200 знаков.','',false);
   if(new Set(options.map(x=>x.normalize('NFKC').toLocaleLowerCase('ru'))).size!==options.length)return present('Есть повтор. Укажи разные варианты, чтобы шансы были равны.','',false);
   present(randomize?options[Math.floor(Math.random()*options.length)]:'Осталось выбрать!', '.pick '+options.join(' | '),randomize)
  }else {
   const value=get('text');
   present(value?fixLayout(value):'Вставь текст выше.',value?'.layout '+value:'',!!value)
  }
 }
 $('laboratory').addEventListener('input',()=>compute());
 if(pick&&!lite())spriteReady('/dice.webp');
 $('laboratory').onsubmit=e=>{
  e.preventDefault();hap();
  if(pick&&!lite()){
   const form=e.currentTarget,field=$('lab-options');
   if(field.disabled)return;
   playModel(document.querySelector('.die'),'/dice.webp',960);
   field.disabled=true;form.querySelector('button').disabled=true;
   present('Выбираю…','',false);
   setTimeout(()=>{if(!form.isConnected)return;field.disabled=false;form.querySelector('button').disabled=false;compute(true);hap()},930)
  }else compute(true)
 };
 compute()
}
const reduced=()=>matchMedia('(prefers-reduced-motion:reduce)').matches;
const lite=()=>document.documentElement.classList.contains('lite')||reduced();
const spriteCache={};
function spriteReady(url){
 if(!spriteCache[url]){
  const img=new Image();img.src=url;
  spriteCache[url]=img;
 }
 const img=spriteCache[url];return img.complete&&img.naturalWidth>0
}
function playModel(el,url,ms){
 if(lite()||!el||el.classList.contains('play'))return;
 const animated=spriteReady(url);
 el.classList.add('play');
 if(animated){
  el.style.backgroundImage='url("'+url+'")';
  el.style.backgroundSize='800% 400%';
 }
 const start=performance.now();
 function frame(t){
  const index=Math.max(0,Math.floor((t-start)/ms*32));
  if(index>31||!el.isConnected||document.hidden){
   el.classList.remove('play');
   el.style.backgroundImage=el.style.backgroundSize=el.style.backgroundPosition='';
   return
  }
  if(animated)el.style.backgroundPosition=(index%8)*100/7+'% '+Math.floor(index/8)*100/3+'%';
  requestAnimationFrame(frame)
 }
 frame(start)
}
/*__MOTION__*/
function initMascot(){
 const hero=document.querySelector('.hero'),actor=document.querySelector('.mascot');
 function wave(){playModel(actor,'/mascot.webp',1270)}
 $('wave').onclick=()=>{hap();wave();if(lite())toast('Дай пять!')};
 if(lite())return;
 spriteReady('/mascot.webp');
 const img=spriteCache['/mascot.webp'];
 const intro=()=>{if(TAB==='home'&&!$('ov').firstChild&&!document.hidden)wave()};
 if(img.complete)intro();else img.addEventListener('load',intro,{once:true});
 hero.addEventListener('pointermove',e=>{
  const bounds=hero.getBoundingClientRect();
  const x=(e.clientX-bounds.left)/bounds.width,y=(e.clientY-bounds.top)/bounds.height;
  hero.style.setProperty('--lx',x*100+'%');hero.style.setProperty('--ly',y*100+'%');
  actor.style.setProperty('--rx',(0.5-y)*12+'deg');actor.style.setProperty('--ry',(x-.6)*16+'deg');
 },{passive:true});
 hero.addEventListener('pointerleave',()=>{actor.style.removeProperty('--rx');actor.style.removeProperty('--ry')})
}

// A rounded lens maps the backdrop towards the interior only along the bevel.
// WebKit and light mode retain the frosted blur without the SVG filter.
function setupLens(){
 const dock=$('tabs'),filter=$('soft-lens');
 if(lite()||!window.ResizeObserver||!window.chrome||!CSS.supports('backdrop-filter','url("#soft-lens")'))return;
 let prev='';
 function update(){
  const w=dock.offsetWidth,h=dock.offsetHeight;
  if(!w||!h||prev===w+'x'+h)return;
  prev=w+'x'+h;
  const map=document.createElement('canvas');map.width=w;map.height=h;
  const ctx=map.getContext('2d');if(!ctx)return;
  const im=ctx.createImageData(w,h),d=im.data,r=h/2;
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
   const dx=x-Math.min(w-r,Math.max(x,r)),dy=y-r;
   const dist=Math.hypot(dx,dy),t=Math.max(0,Math.min(1,(r-dist)/13));
   const a=Math.sin(Math.acos(t))*Math.pow(1-t,.36);
   const j=4*(x+y*w);
   d[j]=128-115*a*dx/(dist||1);d[j+1]=128-115*a*dy/(dist||1);d[j+2]=128;d[j+3]=255;
  }
  ctx.putImageData(im,0,0);
  const tex=filter.querySelector('feImage');
  for(const el of [filter,tex]){el.setAttribute('width',w);el.setAttribute('height',h)}
  tex.setAttribute('href',map.toDataURL());dock.classList.add('liquid')
 }
 try{new ResizeObserver(update).observe(dock);update()}catch{dock.classList.remove('liquid')}
}
// Fixed local examples. The build obtains them from the bot's formatter.
const PRACTICE=/*__PRACTICE__*/{};
function chatTrial(initial='cute'){
 let draft=0,mode=initial;
 const variants=[['cute','Мило'],['funny','Смешно'],['auto','Автоответ']];
 const choice=([key,label])=>{
  const art=key==='auto'?'<img src="__ART_bubble__" alt="">':
   '<span class="style-art" aria-hidden="true" style="background-position:'+(messageStyleCatalog()[key][1]*100/3)+'% 0"></span>';
  return '<button type="button" data-trial-style="'+key+'" aria-pressed="false">'+art+label+'</button>'
 };
 sheet(sheetTitle('Как ответишь?')+
   '<div class="practice"><div class="practice-head"><span class="practice-avatar">С</span><b>Саша</b><small>'+icon('lock',13)+' Видишь только ты</small></div>'+
   '<div class="practice-messages"><p class="practice-in" id="practice-in"></p>'+
   '<div id="practice-note"></div><button id="practice-out" aria-label="Скопировать ответ" type="button"><span aria-live="polite" id="practice-text"></span>'+icon('copy',17)+'</button></div>'+
   '<button class="practice-swap" id="practice-swap"></button></div>'+
   '<div class="practice-choices" role="group" aria-label="Выбери вариант ответа">'+variants.map(choice).join('')+'</div>'+
   '<p class="practice-hint" id="practice-hint"></p>'+
   '<button type="button" class="btn w" id="practice-apply"></button>'+
   '<div class="practice-links"><button type="button" data-openbot="draft">Своя фраза в боте</button><button type="button" id="more-demos">Другие примеры '+icon('next',14)+'</button></div>');
 const box=$('ov').querySelector('.sheet'),out=$('practice-out'),swap=$('practice-swap'),apply=$('practice-apply');
 box.classList.add('practice-panel');
 function draw(){
  const auto=mode==='auto',data=PRACTICE.drafts[draft],ready=!!ME?.connected&&!ME.access_required&&!ME.offline;
  $('practice-in').textContent=auto?PRACTICE.auto[0]:PRACTICE.incoming;
  $('practice-note').textContent=auto?'Через 5 минут без ответа':'Твоя фраза «'+data.raw+'»';
  $('practice-text').textContent=auto?PRACTICE.auto[1]:data[mode];
  out.dataset.c=$('practice-text').textContent;
  swap.textContent=auto?'Вернуться к стилям':'Другая фраза  ↻';
  $('practice-hint').textContent=auto?'Ответишь сам — Daruv промолчит. Задержку и текст выбираешь ты.':'Нажми на ответ, чтобы скопировать. В чаты ничего не отправится.';
  apply.textContent=ready?(auto?'Настроить автоответ':'Выбрать стиль для чатов'):'Как включить в чате';
  for(const button of box.querySelectorAll('[data-trial-style]')){
   button.setAttribute('aria-pressed',String(button.dataset.trialStyle===mode))
  }
  if(out.animate&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
   out.animate([{transform:'scale(.88) translateY(3px)',opacity:.6},{transform:'scale(1.025)'},{transform:'scale(1)',opacity:1}],{duration:280,easing:'ease-out'})
  }
 }
 for(const button of box.querySelectorAll('[data-trial-style]')){
  button.onclick=()=>{mode=button.dataset.trialStyle;hap();draw()}
 }
 swap.onclick=()=>{if(mode==='auto')mode='cute';else draft=(draft+1)%PRACTICE.drafts.length;hap();draw()};
 apply.onclick=()=>{
  if(!ME?.connected||ME.access_required||ME.offline)return guide();
  if(mode==='auto')openReply();else openMessageStyle()
 };
 $('more-demos').onclick=()=>tour(0);
 draw()
}
function tour(page=0){
 const screens=[
  ['Исправь раскладку','Забыл сменить язык клавиатуры? Напиши мне с точкой в начале.','.layout Ghbdtn!','Привет!','layout','Исправить свой текст'],
  ['Подели счёт','Счёт 1 500 на четверых. Последнее число в команде — чаевые в процентах.','.split 1500 4 10','По 412,50 с человека','split','Посчитать свой счёт'],
  ['Устрой игру','Ответ спрятан. Сначала попробуй угадать пословицу.','.quiz эмодзи','🐺 😨 🌲 🚫','quiz','Сыграть в квиз']
 ];
 const [title,detail,example,result,key,action]=screens[page];
 sheet(sheetTitle(title)+'<p class="mut">'+detail+'</p><div class="tour-bubbles"><div class="demo-request">'+example+'</div><div class="demo-result">'+result+'</div></div>'+
  '<div class="tour-actions"><button data-c="'+example+'">'+icon('copy')+' Скопировать</button><button id="tour-next">'+(page===2?'Все команды':'Дальше')+icon('next')+'</button></div>'+
  '<button class="btn w" data-lab="'+key+'">'+action+'</button><button class="btn w ghost" data-guide>Как подключить к чату</button>');
 $('tour-next').onclick=()=>{if(page===2){closeSheet();setTab('commands')}else tour(page+1)};
 hap()
}

const sections=[];
function setupCommands(){
 let markup='';
 for(const [key,label] of Object.entries(G)){
  const group=items.filter(it=>it.c[0]===key);
  if(!group.length)continue;
  markup+='<section id="g-'+key+'"><h3 class="gt">'+esc(label)+'</h3>';
  for(const item of group){
   const {i,c,name,caption}=item;
   markup+='<article class="card" id="cm-'+i+'"><div class="ch">'+
    '<button class="command-open" data-o="'+i+'" aria-haspopup="dialog"><span class="ic">'+icon(symbols[name]||GI[key],22)+'</span>'+
    '<span class="ci"><span class="cn">'+esc(name)+'</span><span class="cs">'+esc(caption)+'</span></span></button>'+
    '<button class="cp" data-c="'+esc(c[4][0])+'" aria-label="Скопировать пример '+esc(name)+'" >'+icon('copy',20)+'</button></div></article>';
  }
  markup+='</section>';sections.push({key,group});
 }
 $('list').innerHTML=markup+'<div id="missing" role="status" hidden></div>';
 sections.forEach(g=>{g.node=$('g-'+g.key);g.group.forEach(it=>it.node=$('cm-'+it.i))});
 renderCmds()
}
function renderCategories(){
 const groupLabels={all:'Все',saved:'Избранное',...G};
 $('categories').innerHTML=Object.entries(groupLabels).filter(([key])=>['all','saved'].includes(key)||items.some(it=>it.c[0]===key&&!!it.c[5]===(FILT==='plus'))).map(([key,label])=>
  '<button class="chip" data-cat="'+key+'" aria-pressed="'+(key===category)+'">'+esc(label)+'</button>').join('')
}
function normalQuery(value){return value.normalize('NFKC').toLocaleLowerCase('ru').replace(/ё/g,'е').trim()}
function catalogMatches(query){
 if(!query)return items;
 function match(raw){
  const dotted=raw.startsWith('.'),term=raw.replace(/^\.+/,'');
  const exact=items.filter(it=>it.name.slice(1)===term||normalQuery(it.c[2].slice(1))===term);
  if(exact.length)return exact;
  if(dotted)return items.filter(it=>it.name.slice(1).startsWith(term)||normalQuery(it.c[2].slice(1)).startsWith(term));
  const words=term.match(/[\p{L}\p{N}_]+/gu)||[];
  const core=words.filter(w=>!searchHints.skip.includes(w));
  if(!words.length)return [];
  return items.filter(it=>(core.length?core:words).every(w=>it.terms.includes(w)))
 }
 const found=match(query);
 if(found.length||query.startsWith('.'))return found;
 return match(normalQuery(fixLayout(query)))
}
function renderCmds(){
 const q=normalQuery($('q').value.slice(0,128)),plus=FILT==='plus',matches=new Set(catalogMatches(q));
 $('clear-search').classList.toggle('hidden',!$('q').value);
 let found=0,other=0;
 for(const section of sections){
  let count=0;
  for(const it of section.group){
   const inCategory=category==='all'||category===it.c[0]||(category==='saved'&&pinned.has(it.name));
   const match=inCategory&&matches.has(it);
   const visible=match&&!!it.c[5]===plus;
   if(visible)count++;else if(match)other++;
   it.node.hidden=!visible;
  }
  found+=count;section.node.hidden=!count;
 }
 $('found').textContent=countText(found);
 const hint=$('missing');hint.hidden=!!found;
 if(!found)hint.innerHTML=other?empty('search','Есть в разделе «'+(plus?'База':'Plus')+'»',countText(other)+' по запросу «'+q.slice(0,40)+'»','<button class="btn ghost" data-switch>Показать</button>'):empty('search',category==='saved'?'Нет избранных команд':'Ничего не найдено',category==='saved'?'Открой команду и нажми «В избранное».':'Попробуй другую команду или категорию.','<button class="btn ghost" data-reset>Сбросить фильтры</button>');
}
function setFilter(k){
 if(!['base','plus'].includes(k))return;
 $('seg').querySelector('.ind').style.transform='translateX('+(k==='plus'?100:0)+'%)';
 if(k===FILT)return;
 FILT=k;
 if(category!=='saved')category='all';
 renderCategories();
 for(const b of $('seg').querySelectorAll('button')){
  const on=b.dataset.f===k;b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on))
 }
 renderCmds();hap()
}
function copyDone(button){
 if(!button)return;
 if(button.matches('.cp,.example')){
  const mark=button.querySelector('svg');
  if(mark)mark.outerHTML=icon('check',20);
 }
 button.classList.add('ok');clearTimeout(button.doneTimer);
 button.doneTimer=setTimeout(()=>{
  button.classList.remove('ok');
  if(button.matches('.cp,.example')){
   const mark=button.querySelector('svg');if(mark)mark.outerHTML=icon('copy',20)
  }
 },1100)
}
function describeCommand(i){
 const {c}=items[i];
 const examples=[...new Set(c[4])].map(v=>'<button class="example" data-c="'+esc(v)+'" aria-label="Скопировать пример '+esc(v)+'">'+esc(v)+icon('copy',20)+'</button>').join('');
 const name=items[i].name;
 const interactive=localLabs.includes(name.slice(1))?'<button class="btn w" data-lab="'+name.slice(1)+'">Попробовать здесь</button>':'';
 const personal=!searchHints.chatOnly.includes(name);
 const help=(personal?'Отправь боту или в подключённый чат.':'Напиши в подключённом чате.')+
  (['.tr','.stt','.tts'].includes(name)?' Выбранный текст или запись получит Google. Не отправляй секреты.':'');
 const pin='<button class="pin btn ghost w" data-pin="'+name+'" aria-pressed="'+pinned.has(name)+'">'+icon('bookmark')+pinLabel(name)+'</button>';
 const upsell=c[5]&&ME?.plus?.state==='none'?'<button class="btn w" data-pay>Узнать о Plus</button>':'';
 sheet('<button class="close" aria-label="Закрыть" data-close="1">'+icon('x',22)+'</button><h3>'+esc(c[1])+'</h3><div class="detail-sub">'+esc(c[2])+' · '+(c[5]?'Daruv Plus':'Бесплатно')+'</div><p class="detail-description">'+esc(c[3])+'</p>'+commandPreview(c)+interactive+'<p class="private-tip">'+help+'</p><p class="label">' +(c[4].length>1?'Примеры':'Скопировать команду')+'</p>'+examples+upsell+pin);
 hap()
}

let profileFlight=null,profileAt=0,replyAt=0,replyData=null,replyRev=0,accountEpoch=0;
function clearPersonalView(){
 accountEpoch++;replyRev++;prefRevision++;
 replyData=null;replyAt=0;profileAt=0;
 if($('ov').firstChild)closeSheet();
 if($('adm').classList.contains('on'))closeChat();
 $('reply-state').classList.remove('enabled');
 $('reply-state').textContent='Нужен вход';
 musSetup(null)
}
function updateReply(data){
 if(!data)return;
 replyAt=Date.now();replyData=data;
 const state=$('reply-state'),on=!!homeAutoText(data);
 state.textContent=on?(ME?.connected?'Включён':'Сохранён'):'Выключен';state.classList.toggle('enabled',on&&!!ME?.connected)
}
function loadMe(force=true){
 if(!INIT){renderMe();return Promise.resolve(null)}
 if(profileFlight)return profileFlight;
 if(!force&&ME&&!ME.offline&&Date.now()-profileAt<18000)return Promise.resolve(ME);
 if(!ME)$('me').innerHTML='<div class="skeleton" role="status" aria-label="Загружаем профиль"></div>';
 const rev=replyRev;
 profileFlight=api('/api/me').then(function(d){
  const changedUser=Boolean(ME?.id&&ME.id!==d.id);
  if(changedUser||ME?.id&&d.access_required)clearPersonalView();
  if($('adm').classList.contains('on')&&!d.admin){
   if($('ov').firstChild)closeSheet();
   closeChat()
  }
  if(d.access_required){
   $('reply-state').textContent='Попробовать';
   ME=d;profileAt=0;replyData=null;replyAt=0;
   discardHistory();syncPrefs();renderIdentity();renderMe();
   if(TAB==='chats')historyGate(0);
   return d
  }
  if(ME&&(ME.id!==d.id||ME.plus?.state!==d.plus?.state||ME.preferences?.history!==d.preferences?.history||ME.chats!==d.chats))discardHistory();
  profileAt=Date.now();ME=d;renderIdentity();renderCmds();musSetup(d.music);renderMe();syncPrefs();
  if(changedUser||rev===replyRev&&!replySave)updateReply(d.auto);
  checkServerPayment(d);
  if(TAB==='chats'&&!CHAT_FETCH&&!CHAT_LOADED)loadChats();
  return d
 }).catch(function(status){
  const u=tg?.initDataUnsafe?.user;
  if(status===401||status===403)clearPersonalView();
  if($('adm').classList.contains('on')){if($('ov').firstChild)closeSheet();closeChat()}
  ME={name:u?.first_name||'Daruv',username:u?.username,id:u?.id,offline:true,expired:status===401,plus:{state:'none'}};
  profileAt=0;replyData=null;replyAt=0;
  $('reply-state').textContent='Нет связи';musSetup(null);
  discardHistory();renderIdentity();renderMe();syncPrefs();
  if(TAB==='chats')historyGate(status)
 }).finally(()=>{profileFlight=null});
 return profileFlight
}
function renderMe(){
 const d=ME,box=$('me');
 if(d?.expired){box.innerHTML=empty('lock','Сеанс завершён','Открой Mini App заново из Telegram.','<button class="btn ghost" data-openbot>К боту</button>');return}
 if(d?.access_required){
  box.innerHTML=empty('user','Нужен /start','Для профиля и баланса проверь доступ в боте. Пробный чат уже доступен на главной.',
   '<button class="btn ghost" data-openbot="access">Проверить доступ</button>');return
 }
 if(!d){box.innerHTML=empty('user','Вход через Telegram','Открой приложение в Telegram, чтобы увидеть подписку и баланс.','<a class="btn ghost" rel="noopener" href="https://t.me/daruv_bot">Перейти в бот</a>');return}
 const p=d.plus||{},nm=d.name||'Пользователь',always=p.state==='forever',active=p.state==='active';
 const price=liveOffer();
 const summary=price?'30 дней за '+price.price+' ★ вместо '+price.base+' ★ до '+new Date(price.expires*1000).toLocaleString('ru',{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'}):p.trial&&active?'Пробный доступ до '+new Date(p.until*1000).toLocaleString('ru',{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'})+'. Автосписаний нет.':always?'Бессрочная подписка':active?'До '+new Date(p.until*1000).toLocaleDateString('ru',{day:'numeric',month:'long',year:'numeric'})+' · '+(p.until*1000-Date.now()<86400000?Math.max(1,Math.ceil((p.until*1000-Date.now())/60000))+' мин':daysText(p.days)):'Все команды и история сообщений';
 box.innerHTML='<header class="pf">'+avatar(nm,d.id,d.photo)+'<div><h2>'+esc(nm)+'</h2><p class="nk">'+(d.username?'@'+esc(d.username):'ID '+esc(d.id))+'</p></div></header>'+
 (d.offline?'<p class="notice">Нет связи с сервером</p><button class="btn ghost w" data-reload-me>Повторить</button>':
 '<section class="profile-plan"><div class="sbt"><b>'+icon('shine',19)+'Daruv Plus</b>'+(always?'':'<button data-pay="1">'+(active?'Продлить':'Подключить')+'</button>')+'</div><p class="mut">'+summary+'</p></section>'+
 '<div class="stats"><div class="stat glass"><span class="mut">Баланс</span><b>'+esc(d.balance||0)+icon('star',18)+'</b></div><div class="stat glass"><span class="mut">Чаты</span><b>'+esc(d.chats||0)+'</b></div></div>')+
 '<div class="profile-actions">'+(!d.offline&&d.bot?'<button class="quick-row" data-invite="1"><span class="quick-icon">'+icon('users')+'</span><span class="quick-text"><b>Пригласить друга</b><small>+1 день Plus</small></span><span class="quick-chevron">'+icon('next')+'</span></button>':'')+
 (d.admin?'<button class="quick-row" data-admin="1"><span class="quick-icon">'+icon('shield')+'</span><span class="quick-text"><b>Админ-панель</b></span><span class="quick-chevron">'+icon('next')+'</span></button>':'')+'</div>'
}
const positions={home:0,commands:0,chats:0,me:0};
function setTab(t){
 const keys=['home','commands','chats','me'],i=keys.indexOf(t);
 if(i===-1)return;
 $('ind').style.transform='translateX('+(100*i)+'%)';
 if(t===TAB){
  if(window.scrollY>5)window.scrollTo({top:0,behavior:lite()?'instant':'smooth'});
  return
 }
 if(document.activeElement===$('q'))$('q').blur();
 positions[TAB]=window.scrollY;
 $('p-'+TAB).classList.add('hidden');
 $('p-'+t).classList.remove('hidden');
 TAB=t;syncBack();
 for(const el of $('tabs').querySelectorAll('button')){
  const on=el.dataset.t===t;
  el.classList.toggle('on',on);
  if(on)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current')
 }
 if(t==='me')loadMe(false);
 if(t==='chats')loadMe(false).then(()=>{if(TAB==='chats')loadChats()});
 window.scrollTo(0,positions[t]);hap()
}
function copy(text,btn){
 function good(){
  copyDone(btn);
  try{tg.HapticFeedback.notificationOccurred('success')}catch{}
  if(!btn||!btn.matches('.cp,.example'))toast('Скопировано')
 }
 function fallback(){if(execCopy(text))good();else manualCopy(text)}
 if(navigator.clipboard?.writeText){try{navigator.clipboard.writeText(text).then(good,fallback);return}catch{}}
 fallback()
}
function bindSlider(el,key,selected,change){
 const ind=el.querySelector('.ind, #appearance i'),choices=[...el.querySelectorAll('button')];
 let track=null;
 function restore(){
  el.classList.remove('tracking');track=null;
  if(key==='mode'){ind.style.transform='';return}
  ind.style.transform='translateX('+(choices.findIndex(b=>b.dataset[key]===selected())*100)+'%)'
 }
 el.addEventListener('pointerdown',e=>{
  if(!e.isPrimary||e.button!==0||!e.target.closest('button'))return;
  const r=choices[0].getBoundingClientRect();
  track={x:e.clientX,y:e.clientY,id:e.pointerId,left:r.left,width:r.width,active:false}
 });
 el.addEventListener('pointermove',e=>{
  if(!track||track.id!==e.pointerId)return;
  if(!track.active){
   const dx=Math.abs(e.clientX-track.x),dy=Math.abs(e.clientY-track.y);
   if(dy>8&&dy>dx){restore();return}
   if(dx<10||dx<dy*1.25)return;
   track.active=true;try{el.setPointerCapture(track.id)}catch{}el.classList.add('tracking')
  }
  const pos=(e.clientX-track.left)/track.width-.5;
  track.pos=Math.min(choices.length-1,Math.max(0,pos));
  ind.style.transform='translateX('+(100*track.pos)+'%)'
 });
 el.addEventListener('pointerup',e=>{
  if(!track||track.id!==e.pointerId)return;
  if(track.active){change(choices[Math.round(track.pos)].dataset[key]);restore()}else track=null
 });
 for(const type of ['pointercancel','lostpointercapture'])el.addEventListener(type,e=>{if(track?.id===e.pointerId&&(type==='pointercancel'||e.target===el))restore()})
}
function bindSwipe(){
 bindSlider($('tabs'),'t',()=>TAB,setTab);
 bindSlider($('seg'),'f',()=>FILT,setFilter);
 bindSlider($('appearance'),'mode',()=>DaruvTheme.mode,DaruvTheme.choose);
 const shell=$('shell'),order=['home','commands','chats','me'];let start;
 shell.addEventListener('touchstart',e=>{
  start=null;
  if(e.touches.length!==1||shell.inert||e.target.closest('input,textarea,select,a,label,video,audio,[contenteditable],#seg,.chips,#appearance')||$('ov').firstChild)return;
  const p=e.touches[0];if(p.clientX<22||p.clientX>innerWidth-22)return;
  start={x:p.clientX,y:p.clientY,t:e.timeStamp}
 },{passive:true});
 shell.addEventListener('touchmove',e=>{
  if(!start)return;
  if(e.touches.length!==1){start=null;return}
  const dx=e.touches[0].clientX-start.x,dy=e.touches[0].clientY-start.y;
  if(Math.abs(dy)>12&&Math.abs(dy)>Math.abs(dx))start=null;
 },{passive:true});
 shell.addEventListener('touchcancel',()=>start=null,{passive:true});
 shell.addEventListener('touchend',e=>{
  if(!start)return;
  const p=e.changedTouches[0],dx=p.clientX-start.x,dy=p.clientY-start.y,dt=e.timeStamp-start.t;
  start=null;
  const next=order[order.indexOf(TAB)+(dx<0?1:-1)];
  if(next&&dt<690&&Math.abs(dx)>=62&&Math.abs(dx)>=Math.abs(dy)*1.8){
   if(e.cancelable)e.preventDefault();
   setTab(next);playUiSound()
  }
 },{passive:false});
}


/* Background music retains the user's saved preference. */
var BGM=null,MPREF='0';try{MPREF=localStorage.getItem('daruv_mus')||'0'}catch(e){}
function musUI(){var on=!!BGM&&!BGM.paused;$('mus').classList.toggle('play',on);$('mus').setAttribute('aria-pressed',String(on));$('mus').setAttribute('aria-label',on?'Выключить музыку':'Включить музыку')}
function musPlay(){if(!BGM||!BGM.getAttribute('src'))return;var p=BGM.play();if(p&&p.catch)p.catch(function(){})}
function musSetup(m){BGM=BGM||$('bgm');if(!m){try{BGM.pause()}catch(e){}BGM.removeAttribute('src');BGM.removeAttribute('data-v');$('mus').classList.add('hidden');musUI();return}if(BGM.getAttribute('data-v')!==String(m.v)||(!BGM._was&&BGM.paused&&!BGM.src.endsWith(au()))){BGM.src='/api/music?v='+encodeURIComponent(m.v)+au();BGM.setAttribute('data-v',m.v);BGM.volume=.6}$('mus').classList.remove('hidden');musUI()}
function musToggle(){if(!BGM)return;if(BGM.paused){MPREF='1';musPlay()}else{MPREF='0';BGM.pause()}try{localStorage.setItem('daruv_mus',MPREF)}catch(e){}}
function firstTap(e){var t=e.target;if(MPREF==='1'&&BGM&&BGM.paused&&BGM.getAttribute('src')&&!(t.closest&&t.closest('#mus')))musPlay()}
function renderAdminCards(){var m=ME&&ME.music;$('amusic').innerHTML='<div class="sbt"><b>'+icon('music',17)+'Музыка</b><span class="pill'+(m?' on':'')+'">'+(m?'Добавлена':'Нет трека')+'</span></div><div class="mut" style="margin-top:10px">'+(m?esc(m.name):'Фоновый трек для приложения. MP3, M4A, OGG или WAV до 12 МБ.')+'</div><div class="grid2" style="margin:15px 0 0"><button class="btn sm white" data-mus="add">'+(m?'Заменить трек':'Добавить трек')+'</button>'+(m?'<button class="btn sm ghost" data-mus="del">Удалить</button>':'')+'</div>'}
function refreshMe(){return loadMe().then(()=>{if(adminActive())renderAdminCards()})}
function musUpload(f){if(!f)return;if(f.size>12*1048576){toast('Файл больше 12 МБ');return}toast('Загружаю музыку…');fetch('/api/admin/music?name='+encodeURIComponent(f.name.slice(0,80)),{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/octet-stream'},body:f}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})}).then(function(){toast('Музыка добавлена');loadStorage();return refreshMe()}).catch(function(e){toast(e&&e.error==='format'?'Нужен MP3, M4A, OGG или WAV':e&&e.error==='too_big'?'Файл больше 12 МБ':'Не удалось загрузить музыку')})}
function musRemove(){
 const session=adminEpoch;
 confirmAdminAction('Убрать музыку из приложения?',async()=>{
  if(!adminActive(session))return;
  try{
   await post('/api/admin/music/delete',{});
   if(!adminActive(session))return;
   toast('Музыка удалена');loadStorage();await refreshMe()
  }catch{toast('Не получилось удалить музыку')}
 })
}

/* Admin storage and backups. These controls are only opened by an admin. */
var MAKING_BACKUP=false;
function loadStorage(){if(!adminActive())return;const session=adminEpoch;return api('/api/admin/storage').then(function(d){
  if(!adminActive(session))return;
  var good=d.configured_for_persistence&&d.database_exists&&d.integrity==='ok',state=d.configured_for_persistence?'Папка хранилища настроена':'Папка хранилища не настроена',last=d.latest_backup?new Date(d.latest_backup*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'Пока нет';
  $('storage-card').innerHTML='<div class="sbt"><b>'+icon('storage',17)+'Хранилище</b><span class="pill'+(good?' on':'')+'">'+(d.integrity==='ok'?'База проверена':'Нужна проверка')+'</span></div><div class="storage-meta '+(good?'storage-state':'storage-error')+'">'+icon(good?'check':'shield',14)+state+'</div><div class="storage-metrics"><div><b>'+esc(d.users)+'</b><span>Людей</span></div><div><b>'+esc(d.active_subscriptions)+'</b><span>Подписок</span></div><div><b>'+esc(d.custom_photos)+'</b><span>Своих фото</span></div></div>'+(d.warning?'<div class="notice">'+esc(d.warning)+'</div>':'')+'<p class="mut">Резервная копия включает базу данных и загруженную музыку.</p><div class="storage-meta">'+icon('clock',13)+'Последняя копия: '+esc(last)+'</div>'+(d.needs_backup?'<div class="notice">Создай свежую копию, чтобы сохранить текущее состояние.</div>':'')+'<button class="btn white w sm" data-backup-create="1"'+(MAKING_BACKUP?' disabled':'')+'>'+icon('download',16)+(MAKING_BACKUP?'Создаю копию…':'Скачать свежую копию')+'</button><button class="link-button" style="width:100%;margin-top:5px" data-backups="1">Все резервные копии · '+esc(d.backup_count||0)+'</button>';
}).catch(function(error){if(!adminActive(session)||adminAccessLost(error))return;$('storage-card').innerHTML='<div class="sbt"><b>'+icon('storage',17)+'Хранилище</b></div><p class="mut">Не удалось получить состояние хранилища.</p><button class="btn sm ghost w" data-storage-retry="1">Повторить</button>'})}
function createBackup(btn){if(MAKING_BACKUP)return;MAKING_BACKUP=true;if(btn){btn.disabled=true;btn.textContent='Создаю копию…'}post('/api/admin/backup/create',{}).then(function(d){return downloadBackup(d.name)}).catch(function(){toast('Не удалось создать резервную копию')}).finally(function(){MAKING_BACKUP=false;loadStorage();if(!$('abackuplist').classList.contains('hidden'))loadBackups()})}
function loadBackups(){if(!adminActive())return;const session=adminEpoch;var box=$('abackuplist');box.classList.remove('hidden');box.innerHTML='<div class="mut">Загружаю список…</div>';api('/api/admin/backups').then(function(d){if(!adminActive(session))return;var files=d.files||[];box.innerHTML=files.length?files.map(function(f){return '<div class="row glass backup-row"><div class="rm"><div class="rn">'+esc(f.name)+'</div><div class="rl">'+esc(f.created)+' · '+esc(f.size_mb)+' МБ</div></div><button class="btn sm ghost" data-backup-download="'+esc(f.name)+'" aria-label="Скачать '+esc(f.name)+'">'+icon('download',17)+'</button></div>'}).join(''):'<p class="mut">Резервных копий пока нет. Создай первую кнопкой выше.</p>'}).catch(function(e){if(!adminActive(session)||adminAccessLost(e))return;box.innerHTML='<p class="mut">Не удалось загрузить список копий.</p>'})}
function downloadBackup(name){if(!adminActive())return;const session=adminEpoch;return fetch('/api/admin/backup?name='+encodeURIComponent(name),{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.blob()}).then(function(blob){if(!adminActive(session))return;var url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(url)},1500);toast('Скачивание началось')}).catch(function(){toast('Не удалось скачать резервную копию')})}
var AT=null,ADMIN_REQUEST=0,adminEpoch=0;
function adminActive(epoch=adminEpoch){
 return epoch===adminEpoch&&ME?.admin&&!ME?.offline&&$('adm').classList.contains('on')
}
function adminAccessLost(error){
 const status=error?.status||error;
 if(status!==401&&status!==403)return false;
 if($('ov').firstChild)closeSheet();
 closeChat();loadMe();toast('Доступ к управлению закрыт');
 return true
}
function clearAdmin(){
 adminEpoch++;ADMIN_REQUEST++;AT=null;
 clearTimeout($('aq').h);$('aq').value='';$('mfile').value='';
 for(const id of ['alist','astats','amusic','storage-card','abackuplist'])$(id).replaceChildren();
 $('abackuplist').classList.add('hidden');
}
function confirmAdminAction(message,run){
 const epoch=adminEpoch;
 function confirmed(ok){if(ok&&adminActive(epoch))run()}
 if(!adminActive())return;
 if(tg?.showConfirm){
  try{tg.showConfirm(message,confirmed);return}catch{}
 }
 const host=$('ov').querySelector('.sheet')||$('amusic');
 if($('admin-confirm'))return;
 const panel=document.createElement('div');
 panel.className='admin-confirm';
 panel.innerHTML='<p>'+esc(message)+'</p><div class="grid2"><button class="btn" id="admin-confirm">Да</button><button class="btn ghost" id="admin-cancel">Отмена</button></div>';
 host.append(panel);
 $('admin-confirm').onclick=()=>{panel.remove();confirmed(true)};
 $('admin-cancel').onclick=()=>panel.remove();
 $('admin-cancel').focus()
}
function openAdmin(){if(!ME||!ME.admin)return;renderAdminCards();$('adm').classList.add('on');$('adm').setAttribute('aria-hidden','false');$('tabs').classList.add('hide');$('tabs').inert=true;$('shell').inert=true;$('mus').inert=true;$('aback').focus();try{tg.BackButton.show()}catch(e){}loadAdmin();loadStorage()}
function uname(u){return u.name||(u.username?'@'+u.username:'ID '+u.id)}
function returnMetrics(data){
 if(!data)return '';
 const counts=day=>{
  const n=data['eligible'+day],k=data['returned'+day];
  return n?esc(k)+' из '+esc(n)+' · '+Math.round(k*100/n)+'%':'Пока нет данных'
 };
 return '<section class="glass retention"><h3>Возвращаются ли люди?</h3>'+
  '<p>Новые за 30 дней, которые применили инструмент в первые сутки</p>'+
  '<div>Начали <b>'+esc(data.started)+'</b></div>'+
  '<div>Вернулись на 2-е сутки <b>'+counts(1)+'</b></div>'+
  '<div>Вернулись на 8-е сутки <b>'+counts(7)+'</b></div>'+
  '<p>Учитываются только завершённые сутки с момента регистрации.</p></section>'
}
function loadAdmin(){if(!adminActive())return;var req=++ADMIN_REQUEST;api('/api/admin/users?q='+encodeURIComponent($('aq').value.trim())).then(function(d){if(req!==ADMIN_REQUEST)return;var s=d.stats;$('astats').innerHTML=[['Пользователи',s.users],['Подключили бота',s.connected],['С Daruv Plus',s.plus],['Оплачено',s.stars+' ★'],['Новых за 7 дней',s.new_7d],['Пробовали Plus',s.trials_started],['Сейчас на пробном',s.active_trials],['Платили',s.paid_users],['Приглашённых',s.referrals],['Открыли магазин',s.shop_visitors],['Запросили счёт',s.invoice_users],['По кнопке Daruv',d.growth?.opened||0]].map(function(x){return '<div class="stat glass"><span class="mut">'+x[0]+'</span><b>'+esc(x[1])+'</b></div>'}).join('')+returnMetrics(d.growth);AT=d.users;$('alist').innerHTML=d.users.map(function(u){return '<button class="row glass" data-user="'+u.id+'">'+avatar(uname(u),u.id,'')+'<span class="rm"><span class="rt"><span class="rn">'+esc(uname(u))+'</span><span class="rd">'+(u.plus.state==='none'?'':'Plus')+'</span></span><span class="rl">'+(u.username?'@'+esc(u.username)+' · ':'')+'ID '+u.id+' · '+u.balance+' ★</span></span></button>'}).join('')||empty('users','Никого не нашли','Попробуй поиск по ID или имени.')}).catch(function(e){if(req===ADMIN_REQUEST&&!adminAccessLost(e))$('alist').innerHTML=empty('signal','Не удалось загрузить','Проверь соединение и попробуй ещё раз.')})}
function userSheet(id){var u=(AT||[]).filter(function(x){return x.id==id})[0];if(!u)return;var st=u.plus.state==='forever'?'Безлимит':u.plus.state==='active'?'Plus до '+new Date(u.plus.until*1000).toLocaleDateString('ru'):'Plus выключен';function b(a,t,c,v){return '<button class="btn sm '+(c||'ghost')+'" data-act="'+a+'" data-id="'+u.id+'"'+(v?' data-v="'+v+'"':'')+'>'+t+'</button>'}sheet('<h3>'+esc(uname(u))+'</h3><div class="mut">ID '+u.id+(u.username?' · @'+esc(u.username):'')+'<br>'+st+' · баланс '+u.balance+' ★ · потрачено '+u.spent+' ★</div><div class="grid2">'+b('grant','+7 дней','ghost','7')+b('grant','+30 дней','ghost','30')+b('grant','Безлимит','white','-1')+b('revoke','Снять Plus')+'</div><label class="sr-only" for="amt">Сумма звёзд для баланса</label><input class="inp" id="amt" inputmode="numeric" placeholder="Сумма звёзд для баланса"><div class="grid2">'+b('add','Начислить','white')+b('sub','Списать')+'</div><button class="btn w ghost" data-close="1">Закрыть</button>')}
async function adminAct(el){
 const session=adminEpoch;
 if(!adminActive()||el.disabled)return;
 const action=el.dataset.act,id=Number(el.dataset.id);
 let value=Number(el.dataset.v||0);
 const user=AT?.find(u=>u.id===id);
 if(!user)return;
 if(action==='add'||action==='sub'){
  const raw=$('amt').value.trim();
  if(!/^\d{1,7}$/.test(raw)||Number(raw)<1||Number(raw)>1000000){
   toast('Укажи целое число от 1 до 1 000 000');$('amt').focus();return
  }
  value=Number(raw);
  if(action==='sub'&&value>user.balance){toast('На балансе меньше звёзд');return}
 }
 const apply=async()=>{
  if(el.disabled||!el.isConnected||!adminActive(session))return;
  const inputs=el.closest('.sheet').querySelectorAll('[data-act],#amt');
  inputs.forEach(input=>input.disabled=true);
  try{
   const result=await post('/api/admin/action',{action,user_id:id,value});
   if(!adminActive(session))return;
   AT=(AT||[]).map(u=>u.id===id?result.user:u);
   if(el.isConnected)userSheet(id);
   toast('Готово');loadAdmin();loadStorage()
  }catch(e){
   if(!adminActive(session)||adminAccessLost(e))return;
   inputs.forEach(input=>input.disabled=false);
   toast('Не удалось подтвердить действие. Проверь баланс.');loadAdmin()
  }
 };
 if(action==='revoke'||action==='sub'){
  confirmAdminAction((action==='revoke'?'Снять Plus':'Списать '+value+' ★')+' у '+uname(user)+'?',apply)
 }else await apply()
}

/* Chats and saved messages. */
function fmtT(ts){var d=new Date(ts*1000),n=new Date();if(d.toDateString()===n.toDateString())return d.toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});return d.toLocaleDateString('ru',{day:'numeric',month:'short'})}
var TL={photo:'Фото',video:'Видео',voice:'Голосовое',video_note:'Кружок',audio:'Аудио',document:'Файл',sticker:'Стикер',animation:'GIF',other:'Сообщение'};
function lastText(m){return m.t?m.t:(TL[m.k]||'Сообщение')}
function locked(){return empty('lock','Сохрани важное с Plus','Переписка, удалённые и изменённые сообщения из подключённых чатов — в одном месте.','<button class="btn" data-pay="1">Купить Daruv Plus</button>')}
/*__HISTORY__*/
async function openPeer(id){
 var c=(CHATS||[]).find(x=>x.id==id);if(!c)return;
 sheet('<h3>Собеседник</h3><section aria-label="Карточка собеседника" class="peer-details" id="peer-card"></section><div class="peer-actions"><button type="button" class="btn ghost w" id="peer-telegram" hidden>Открыть в Telegram</button><button type="button" class="btn ghost w" data-close="1">К переписке</button></div>');
 var node=$('peer-card'),telegram=$('peer-telegram'),panel=node.closest('.sheet');
 panel.classList.add('peer-sheet');panel.setAttribute('aria-label','Профиль собеседника');
 function draw(d){
   var username=String(d.username||'').trim().replace(/^@/,'');
   if(!/^[a-zA-Z0-9_]{3,32}$/.test(username))username='';
   var name=String(d.name||'').trim()||(username?'@'+username:'Собеседник');
   var bio=String(d.bio||'').trim();
   node.innerHTML='<header class="peer-identity">'+avatar(name,id,'/api/avatar?id='+id+au())+
    '<div class="peer-identity-text"><h3>'+esc(name)+'</h3>'+
    (username&&name.toLowerCase()!==('@'+username).toLowerCase()?'<span class="peer-handle">@'+esc(username)+'</span>':'')+'</div></header>'+
    (bio?'<section class="peer-bio"><h4>О себе</h4><p>'+esc(bio)+'</p></section>':'');
   telegram.hidden=!username||!tg||!tg.openTelegramLink;
   telegram.onclick=telegram.hidden?null:function(){tg.openTelegramLink('https://t.me/'+username)};
 }
 draw(c);
 try{var d=await api('/api/peer?id='+encodeURIComponent(id));if(node.isConnected)draw(d)}
 catch(e){if(node.isConnected&&(e===401||e===403))historyGate(e)}
}
function closeChat(){CHAT_REQUEST++;clearThread();clearAdmin();$('view').classList.remove('on');$('adm').classList.remove('on');$('view').setAttribute('aria-hidden','true');$('adm').setAttribute('aria-hidden','true');$('tabs').classList.remove('hide');$('tabs').inert=false;$('shell').inert=false;$('mus').inert=false;syncBack();var b=document.querySelector('#tabs button.on');if(b)b.focus()}

/* Profile, plans and Telegram Stars payment. */
/*__PLANS__*/

/* Navigation and accessible interactions. */
function messageStyleCatalog(){
 return {natural:['Без стиля',0],funny:['Смешной',1],cute:['Милый',2],confident:['Уверенный',3],
  cold:['Холодный',4],kind:['Добрый',5],smart:['Умный',6],beautiful:['Красивый',7],
  bold:['Дерзкий',8],lazy:['Ленивый',9],gentle:['Нежный',10],bold_raw:['Дерзкий с матом',11]};
}
var STYLE_DEMOS=/* DARUV_STYLE_PREVIEW */{};
function messageStyleChoices(){var c=messageStyleCatalog(),r={};Object.keys(c).forEach(function(k){r[k]=c[k][0]});return r}
function savedMessageStyle(){
 var key=ME&&ME.preferences&&ME.preferences.outgoing_style;
 return messageStyleChoices()[key]?key:'natural';
}
function syncStyleLabel(){const value=messageStyleChoices()[savedMessageStyle()];$('home-style-label').textContent=value;$('style-tile').textContent=value}
function styleRow(k,style){
 var c=messageStyleCatalog()[k],on=k===style;
 if(!c)return '';
 return '<button type="button" class="style-choice" data-style-choice="'+esc(k)+'" aria-pressed="'+on+'"><span class="style-art" aria-hidden="true" style="background-position:'+((c[1]%4)*100/3)+'% '+(Math.floor(c[1]/4)*50)+'%"></span><span class="style-card-copy"><span class="style-card-head">'+esc(c[0])+'</span><span class="style-bubble">'+esc(STYLE_DEMOS[k]||STYLE_DEMOS.natural||"")+'</span></span><span class="style-select-label">'+(on?'✓ Выбран':'Выбрать')+'</span></button>';
}
function openMessageStyle(){
 if(ME?.access_required)return chatTrial('cute');
 var choices=messageStyleCatalog(),style=savedMessageStyle(),epoch=accountEpoch;
 sheet('<div class="style-sheet-title"><h3>Стиль сообщения</h3><button type="button" class="sheet-done style-reset" id="style-reset"'+(style==='natural'?' disabled':'')+'>Убрать</button><button type="button" class="sheet-done style-close" data-close="1" aria-label="Закрыть">×</button></div><p class="style-heading-note">Стиль оформляет твои исходящие, не заменяя слова. Мат добавляется только в стиле «Дерзкий с матом».</p><div class="style-choices" id="style-choices">'+Object.keys(choices).map(function(k){return styleRow(k,style)}).join('')+'</div>');
 var panel=$('ov').querySelector('.sheet');panel.classList.add('daruv-style-sheet');
 if(ME?.id&&!ME.connected&&!ME.offline){
   panel.querySelector('.style-heading-note').insertAdjacentHTML('beforeend',
     ' Стиль появится в переписке после подключения. <button class="inline-connect" data-openbot="connect">Как подключить?</button>')
 }
 var reset=$('style-reset'),list=$('style-choices'),busy=false;
 var buttons=Array.prototype.slice.call(list.querySelectorAll('button[data-style-choice]'));
 function update(){
   reset.disabled=busy||style==='natural';
   buttons.forEach(function(b){var on=b.dataset.styleChoice===style,action=b.querySelector('.style-select-label');b.disabled=busy;b.setAttribute('aria-pressed',String(on));if(action)action.textContent=on?'✓ Выбран':'Выбрать'});
 }
 async function choose(k){
   if(busy||!choices[k]||k===style)return;
   if(!INIT||!ME||ME.offline||ME.access_required){toast('Открой Mini App через Telegram');return}
   busy=true;update();
   try{
     var d=await post('/api/preferences',{key:'outgoing_style',value:k});
     if(epoch!==accountEpoch||!ME?.preferences||ME.offline||ME.access_required)return;
     ME.preferences.outgoing_style=d.outgoing_style;
     style=d.outgoing_style;syncStyleLabel();
     toast(style==='natural'?'Стиль выключен':ME.connected?'Стиль включён для исходящих':'Стиль сохранён. Осталось подключить чат.');
   }catch(e){toast('Не удалось сохранить стиль')}
   finally{busy=false;if(panel.isConnected)update()}
 }
 buttons.forEach(function(b){b.onclick=function(){choose(b.dataset.styleChoice)}});
 reset.onclick=function(){choose('natural')};
 update();
}

document.addEventListener('click',function(e){var n=e.target.nodeType===1?e.target:e.target.parentElement;if(!n||!n.closest)return;var el;
  if(n.closest('[data-tour]')){chatTrial();return}
  if(n.closest('[data-invite]')){invite();return}
  if(el=n.closest('[data-template]')){$('home-text').value=el.dataset.template;return}
  if(el=n.closest('[data-guide]')){if(el.classList.contains('guide-link')&&ME?.access_required)launchTelegram(botLink('connect'));else if(el.classList.contains('guide-link')&&ME?.offline)loadMe();else guide();return}
  if(el=n.closest('[data-goto]')){if($('ov').firstChild)closeSheet();setTab(el.dataset.goto);return}
  if(el=n.closest('[data-openbot]')){launchTelegram(botLink(el.dataset.openbot));return}
  if(n.closest('#install')){try{tg.addToHomeScreen()}catch{toast('Обнови Telegram для установки ярлыка')}return}
  if(n.closest('[data-support]')){sheet(sheetTitle('Данные и помощь')+'<p class="mut">Историю можно поставить на паузу в профиле, а очистить через /privacy. Перевод, озвучка и распознавание отправляют выбранный материал в Google. Доступ к чатам отключается в Telegram.</p><button class="btn w" data-openbot="support">Связаться с поддержкой</button><button class="btn w ghost" data-openbot="privacy">Управление данными</button>');return}
  if(el=n.closest('[data-lab]')){lab(el.dataset.lab);return}
  if(el=n.closest('[data-pin]')){togglePin(el.dataset.pin,el);return}
  if(el=n.closest('[data-command]')){const it=items.find(i=>i.name===el.dataset.command);if(it)describeCommand(it.i);return}
  if(n.closest('[data-manage]')){category='saved';$('q').value='';setFilter('base');renderCategories();renderCmds();positions.commands=0;setTab('commands');return}
  if(el=n.closest('[data-cat]')){category=el.dataset.cat;for(const b of $('categories').children)b.setAttribute('aria-pressed',String(el===b));renderCmds();hap();return}
  if(el=n.closest('#peer-open')){openPeer(el.dataset.peer);return}
  if(n.closest('[data-style-open]')){openMessageStyle();return}
  if(n.closest('#open-reply')){openReply();return}
  if(n.closest('[data-close]')||n.getAttribute('data-bg')){closeSheet();return}
  if(el=n.closest('[data-mus]')){if(el.dataset.mus==='add')$('mfile').click();else musRemove();return}
  if(el=n.closest('[data-backup-create]')){createBackup(el);return}
  if(n.closest('[data-storage-retry]')){loadStorage();return}
  if(n.closest('[data-backups]')){loadBackups();return}
  if(n.closest('[data-feedback-open]')){
    var reasons=ME.feedback_reasons||{};
    sheet('<h3>Что помешало?</h3>'+Object.entries(reasons).map(([k,v])=>'<button class="btn w ghost" data-feedback="'+esc(k)+'">'+esc(v)+'</button>').join('')+'<button class="btn w" data-close="1">Закрыть</button>');return
  }
  if(el=n.closest('[data-feedback]')){
    el.disabled=true;post('/api/feedback',{reason:el.dataset.feedback}).then(()=>{closeSheet();toast('Спасибо. Ответ учтён.')}).catch(()=>{el.disabled=false;toast('Не удалось отправить ответ')});return
  }
  if(el=n.closest('[data-backup-download]')){downloadBackup(el.dataset.backupDownload);return}
  if(el=n.closest('[data-buy]')){hap('medium');buy(el.dataset.buy);return}
  if(el=n.closest('[data-act]')){hap('medium');adminAct(el);return}
  if(el=n.closest('[data-user]')){userSheet(el.dataset.user);return}
  if(n.closest('[data-admin]')){openAdmin();return}
  if(n.closest('#aback')||n.closest('#back')){closeChat();return}
  if(!n.closest('video,audio,img,a')&&(el=n.closest('[data-msg]'))){if(!String(getSelection()))copy(el.dataset.msg);return}
  if(el=n.closest('[data-c]')){copy(el.dataset.c,el);return}
  if(el=n.closest('[data-o]')){describeCommand(+el.dataset.o);return}
  if(n.closest('[data-switch]')){setFilter(FILT==='base'?'plus':'base');return}
  if(n.closest('[data-reset]')){$('q').value='';category='all';renderCategories();renderCmds();return}
  if(n.closest('[data-pay]')){hap('medium');showPlans();return}
  if(el=n.closest('[data-chat]')){openChat(el.dataset.chat);return}
  if(el=n.closest('#tabs button')){setTab(el.dataset.t);return}
  if(el=n.closest('#seg button')){setFilter(el.dataset.f);return}
  if(n.closest('#clear-search')){$('q').value='';renderCmds();$('q').focus();return}
  if(n.closest('[data-reload-chats]')){loadChats(true);return}
  if(n.closest('[data-reload-me]')){loadMe();return}
});
document.addEventListener('keydown',function(e){var s=$('ov').querySelector('.sheet');if(e.key==='Escape'){if(s)closeSheet();else if($('view').classList.contains('on')||$('adm').classList.contains('on'))closeChat()}if(s&&e.key==='Tab'){var f=Array.prototype.filter.call(s.querySelectorAll('button:not(:disabled),a[href],input,textarea,[tabindex="0"]'),function(x){return x.offsetParent!==null});if(!f.length){e.preventDefault();s.focus();return}var a=f[0],z=f[f.length-1];if(e.shiftKey&&(document.activeElement===a||document.activeElement===s)){e.preventDefault();z.focus()}else if(!e.shiftKey&&(document.activeElement===z||document.activeElement===s)){e.preventDefault();a.focus()}}});
$('q').addEventListener('input',renderCmds);
BGM=$('bgm');BGM.addEventListener('play',musUI);BGM.addEventListener('pause',musUI);
$('mus').addEventListener('click',musToggle);
$('mfile').addEventListener('change',function(){var f=this.files&&this.files[0];this.value='';musUpload(f)});
document.addEventListener('click',firstTap,true);
document.addEventListener('visibilitychange',function(){document.documentElement.classList.toggle('paused',document.hidden);if(document.hidden){if(BGM&&!BGM.paused){BGM._was=1;BGM.pause()}}else if(BGM&&BGM._was){BGM._was=0;musPlay()}});
$('aq').addEventListener('input',function(){clearTimeout(this.h);this.h=setTimeout(loadAdmin,300)});
document.querySelectorAll('[data-icon]').forEach(function(i){i.innerHTML=icon(i.dataset.icon,18)});
try{if(navigator.connection?.saveData||navigator.deviceMemory<=3||navigator.hardwareConcurrency<=2||matchMedia('(prefers-reduced-motion: reduce)').matches)document.documentElement.classList.add('lite')}catch(e){}
function syncBack(){
 try{if(TAB!=='home'||$('ov').firstChild||$('view').classList.contains('on')||$('adm').classList.contains('on'))tg.BackButton.show();else tg.BackButton.hide()}catch{}
}
document.addEventListener('DOMContentLoaded',()=>{
 tg=window.Telegram?.WebApp;
 INIT=tg?.initData||INIT;
 try{tg.ready();tg.expand()}catch{}
 try{tg.BackButton.onClick(()=>{if($('ov').firstChild)closeSheet();else if($('view').classList.contains('on')||$('adm').classList.contains('on'))closeChat();else setTab('home')});syncBack()}catch{}
 DaruvTheme.connect(tg);
 try{tg.disableVerticalSwipes?.()}catch{}
 if(INIT)loadMe();else renderMe();
 const initial=new URLSearchParams(location.search).get('tab');
 if(initial?.startsWith('lab_')&&localLabs.includes(initial.slice(4))){
  Promise.resolve(profileFlight).then(()=>{if(TAB==='home'&&!$('ov').firstChild)lab(initial.slice(4))})
 }else if(initial)setTab(initial);
 try{
  if(tg?.isVersionAtLeast?.('8.0')&&tg.checkHomeScreenStatus){
   tg.checkHomeScreenStatus(st=>{$('install').hidden=!['missed','unknown'].includes(st)});
   tg.onEvent('homeScreenAdded',()=>{$('install').hidden=true;toast('Ярлык добавлен')});
  }
  if(tg?.isVersionAtLeast?.('7.0')){tg.SettingsButton.onClick(()=>{if($('ov').firstChild)closeSheet();if($('shell').inert)closeChat();setTab('me')});tg.SettingsButton.show()}
 }catch{}

},{once:true});
var replySave = null;
setupCommands();syncStyleLabel();initUiGestures();loadPins();renderCategories();initMascot();initProps();setupLens();
$('q').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();e.target.blur()}});
$('q').addEventListener('focus',()=>{document.body.classList.add('typing')});
$('q').addEventListener('blur',()=>{document.body.classList.remove('typing')});

async function openReply(){
 if(ME?.access_required)return chatTrial('auto');
 const epoch=accountEpoch;
 sheet('<button class="reply-close" type="button" data-close aria-label="Закрыть">×</button><section id="home-auto"><h4>Автоответчик</h4><p role="status">Загрузка…</p></section>');
 var panel=$('home-auto');panel.closest('.sheet').classList.add('reply-sheet');
 try{
   if(!INIT||ME?.access_required||ME?.expired){panel.innerHTML='<h4>Автоответчик</h4><p class="mut">Настройки доступны в Telegram.</p><a class="btn w" href="https://t.me/daruv_bot" style="margin-top:20px">Открыть бота</a>';return}
   if(replySave)await replySave.catch(function(){});
   if(!panel.isConnected||accountEpoch!==epoch)return;
   const data=replyData&&Date.now()-replyAt<15000?replyData:await api('/api/auto');
   if(panel.isConnected){replyRev++;updateReply(data)}
   if(!panel.isConnected)return;
   panel.innerHTML=homeAutoMarkup(data);
   var form=$('home-auto-form'),input=$('home-text'),button=$('home-save');
   form.onsubmit=async function(event){
     event.preventDefault();
     if(button.disabled)return;
     var payload=homeAutoPayload(input.value);
     button.disabled=input.disabled=true;button.textContent='Сохраняем…';replyRev++;
     replySave=post('/api/auto',payload);
     try{
       const saved=await replySave;if(epoch!==accountEpoch)return;replyRev++;updateReply(saved);
       if(panel.isConnected){
        if(payload.delayed&&!ME?.connected){
         sheet(sheetTitle('Автоответ сохранён')+'<p class="mut">Он начнёт работать после подключения. В Telegram выбери чат, где собеседник согласен на автоответ.</p>'+
          '<button class="btn w" data-openbot="connect">Как подключить чат</button><button class="btn w ghost" data-close>Позже</button>')
        }else{closeSheet();toast(payload.delayed?'Автоответ сохранён':'Автоответ выключен')}
       }
     }catch(e){
       if(epoch!==accountEpoch)return;
       if(e?.status===401||e?.status===403){clearPersonalView();loadMe();return}
       if(panel.isConnected){button.disabled=input.disabled=false;button.textContent='Сохранить';toast('Не удалось сохранить. Попробуй ещё раз.')}}
     finally{replySave=null}
   };
 }catch(e){
   if(!panel.isConnected)return;
   if(e===401||e===403){clearPersonalView();loadMe();return}
   panel.innerHTML='<h4>Автоответчик</h4><p>Не удалось загрузить текст.</p><button class="btn w" id="reply-retry">Повторить</button>';
   $('reply-retry').onclick=openReply;
 }
}
var preferenceQueue=Promise.resolve(),prefRevision=0;
function persistPreference(key,value){
 if(!INIT||!ME?.preferences||ME.offline||ME.access_required)return;
 const account=ME.id,before=ME.preferences[key],snapshot=Object.assign({},ME.preferences),rev=++prefRevision;
 ME.preferences=Object.assign({},snapshot,{[key]:value});
 preferenceQueue=preferenceQueue.then(()=>post('/api/preferences',{key:key,value:value})).catch(function(){
   if(rev===prefRevision&&ME?.id===account&&ME.preferences&&!ME.offline&&!ME.access_required){
    ME.preferences[key]=before;
    if(key==='sound'){try{localStorage.setItem('daruv_ui_sound',before?'1':'0')}catch{}}
    syncPrefs()
   }
   toast('Не удалось сохранить настройку');
 });
}
function syncPrefs(){
 const history=$('history-pref');
 history.hidden=!ME?.preferences||!!ME.offline||!!ME.access_required;
 history.setAttribute('aria-pressed',String(ME?.preferences?.history!==false));
 $('history-caption').textContent=ME?.preferences?.history===false?'Запись приостановлена':'В выбранных чатах';
 syncStyleLabel();var b=$('ui-sound'),l=$('ui-sound-label');if(b&&l){b.setAttribute('aria-pressed',String(uiSoundEnabled()));l.textContent=uiSoundEnabled()?'Включены':'Выключены'}}
function uiSoundEnabled(){if(ME&&ME.preferences)return !!ME.preferences.sound;try{return localStorage.getItem('daruv_ui_sound')==='1'}catch(e){return false}}
function playUiSound(){
 if(!uiSoundEnabled())return;
 try{
   var Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return;
   var ctx=playUiSound.ctx||(playUiSound.ctx=new Audio());if(ctx.state==='suspended'||ctx.state==='interrupted')ctx.resume().catch(function(){});
   var osc=ctx.createOscillator(),gain=ctx.createGain(),t=ctx.currentTime;
   osc.type='sine';osc.frequency.setValueAtTime(490,t);osc.frequency.exponentialRampToValueAtTime(360,t+.08);
   gain.gain.setValueAtTime(.0001,t);gain.gain.exponentialRampToValueAtTime(.055,t+.012);gain.gain.exponentialRampToValueAtTime(.0001,t+.11);
   osc.connect(gain);gain.connect(ctx.destination);osc.start(t);osc.stop(t+.12);osc.onended=function(){osc.disconnect();gain.disconnect()};
 }catch(e){}
}
function initBrandBonus(){
 var taps=0,last=0,pending=false,finished=false;
 $('home-mark').addEventListener('click',function(){
   if(!INIT||pending||finished)return;
   var now=Date.now();
   taps=now-last>1800?1:taps+1;
   last=now;
   if(taps!==7)return;
   taps=0;pending=true;
   post('/api/bonus/redeem',{}).then(function(d){
     finished=true;
     if(d.status==='granted'){
       toast('Пасхалка найдена! +1 день Daruv Plus');
       loadMe();
     }else if(d.status==='already'){toast('Этот бонус уже получен')}
     else if(d.status==='forever'){toast('Пасхалка найдена. У тебя уже Plus навсегда')}
   }).catch(function(e){toast(e&&e.error==='start_required'?'Сначала открой бота через /start':'Не удалось получить бонус. Попробуй ещё раз')})
     .finally(function(){pending=false});
 });
}

function initUiGestures(){
 $('history-pref').onclick=()=>{
   if(!ME?.preferences||ME.offline)return;
   const enabled=ME.preferences.history===false;
   sheet(sheetTitle(enabled?'Возобновить запись?':'Приостановить запись?')+
    '<p class="mut">'+(enabled?'Новые сообщения выбранных чатов снова будут сохраняться в истории. Убедись, что собеседники согласны.':'Новые сообщения и вложения не попадут в историю Daruv. Ранее сохранённые останутся. Команды и автоответы продолжат работать.')+'</p>'+
    '<button class="btn w" id="history-ok">'+(enabled?'Возобновить':'Приостановить')+'</button><button class="btn w ghost" data-close>Отмена</button>');
   $('history-ok').onclick=async function(){
    this.disabled=true;
    try{
     await preferenceQueue;
     const result=await post('/api/preferences',{key:'history',value:enabled});
     ME.preferences.history=result.history;discardHistory();syncPrefs();
     if(this.isConnected)closeSheet();toast(enabled?'История включена':'Запись приостановлена')
    }catch{this.disabled=false;toast('Не удалось изменить настройку')}
   }
 };

 initBrandBonus();
 document.addEventListener('click',function(e){
   var button=e.target.closest&&e.target.closest('button');
   if(button&&!button.disabled&&button.id!=='ui-sound')playUiSound();
 },true);
 var sound=$('ui-sound'),label=$('ui-sound-label');function syncSound(){var on=uiSoundEnabled();sound.setAttribute('aria-pressed',String(on));label.textContent=on?'Включены':'Выключены'}syncSound();
 sound.onclick=function(){var on=!uiSoundEnabled();persistPreference('sound',on);try{localStorage.setItem('daruv_ui_sound',on?'1':'0')}catch(e){}syncSound();hap();playUiSound()};
 bindSwipe();
 var sheetStart=null,overlay=$('ov');
 overlay.addEventListener('touchstart',function(e){sheetStart=null;var panel=e.target.closest('.sheet');if(!panel||panel.scrollTop>0||e.touches.length!==1||e.target.closest('button,input,textarea,select,a'))return;var p=e.touches[0];if(p.clientY-panel.getBoundingClientRect().top>62)return;sheetStart={x:p.clientX,y:p.clientY,t:Date.now()}},{passive:true});
 overlay.addEventListener('touchend',function(e){if(!sheetStart)return;var p=e.changedTouches[0],dy=p.clientY-sheetStart.y,dx=p.clientX-sheetStart.x,dt=Date.now()-sheetStart.t;sheetStart=null;if(dt<750&&dy>75&&dy>Math.abs(dx)*1.6)closeSheet()},{passive:true});
 overlay.addEventListener('touchcancel',function(){sheetStart=null},{passive:true});
}


function refreshMedia(){
 if(!INIT||document.hidden||!ME)return;
 if(ME.offline||ME.media_expires<Date.now()/1000+600||(ME.plus?.state==='active'&&ME.plus?.until<=Date.now()/1000)){
  loadMe().then(d=>{if(d&&TAB==='chats'&&CHATS)loadChats(true)})
 }
}
document.addEventListener('visibilitychange',refreshMedia);
setInterval(refreshMedia,60000);
