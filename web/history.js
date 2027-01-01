/* Chat list and message pages use opaque cursors. Keep text and read markers
   in this session only. Closing a thread discards its messages and URLs. */
var CHAT_FETCH=null,CHAT_LOADED=0,CHAT_EPOCH=0,CHAT_REQUEST=0;
let listBefore=null,thread=null;
const readMarks=new Map();

function discardHistory(){
 CHAT_EPOCH++;
 CHAT_REQUEST++;
 CHAT_FETCH=null;
 CHAT_LOADED=0;
 listBefore=CHATS=null;
 readMarks.clear();
 $('chats').replaceChildren();
 $('chat-filters').hidden=true;
 $('chat-search').value='';
 $('deleted-only').setAttribute('aria-pressed','false');
 $('history-mode').hidden=true;
 if($('view').classList.contains('on')){
  if($('ov').firstChild)closeSheet();
  closeChat()
 }
 clearThread()
}
function clearThread(){
 if(thread){
  // An in-flight request can still own this object until its timeout.
  thread.pin=thread.selected=thread.peer=null;
  thread.seen.clear()
 }
 thread=null;
 // A detached media element can keep playing after a conversation closes.
 for(const media of $('msgs').querySelectorAll('audio,video')){
  media.pause();media.removeAttribute('src');media.load()
 }
 $('msgs').replaceChildren();
 $('vav').replaceChildren();
 $('vn').textContent=$('vs').textContent='';
 delete $('peer-open').dataset.peer;
 $('thread-find').hidden=true;
 $('thread-query').value='';
 $('thread-hits').textContent='';
 $('thread-prev').disabled=$('thread-next').disabled=true;
 $('show-search').setAttribute('aria-expanded','false')
}
function recentAccess(){
 const plus=ME?.plus;
 return !ME?.offline&&!ME?.access_required&&!!plus&&
  (plus.state==='forever'||(plus.state==='active'&&plus.until*1000>Date.now()))
}
function historyGate(status){
 const changed=(status===401||status===403)&&recentAccess();
 discardHistory();
 const guest=!INIT,expired=status===401;
 const profile=guest||expired||ME?.access_required;
 if(changed&&!expired){
  $('chats').innerHTML='<div class="skeleton" role="status" aria-label="Проверяем доступ"></div>'
 }else if(status===403&&!profile){
  $('chats').innerHTML=locked()
 }else if(profile){
  $('chats').innerHTML=empty('lock',expired?'Войди снова':guest?'Открой чаты в Telegram':'Подключи Daruv',
   expired?'Сеанс Telegram закончился. Закрой приложение и запусти его из бота.':guest?'История доступна внутри бота.':'Сначала открой /start в Telegram.',
   '<button class="btn ghost" data-openbot="access">Открыть бота</button>')
 }else {
  $('chats').innerHTML=empty('signal','Не удалось загрузить чаты','Проверь соединение и попробуй ещё раз.',
   '<button class="btn ghost" data-reload-me>Повторить</button>')
 }
 // Access can be revoked while a conversation is open. Refresh the profile
 // once so an expired login isn't treated as a request to buy Plus.
 if(changed){
  const epoch=CHAT_EPOCH;
  CHAT_FETCH=loadMe().finally(()=>{
   if(epoch!==CHAT_EPOCH)return;
   CHAT_FETCH=null;
   if(!expired)$('chats').innerHTML=empty('lock','История недоступна','Проверь доступ и попробуй снова.',
     '<button class="btn ghost" data-reload-me>Повторить</button>')
  })
 }
}
function unread(c){return Math.max(0,(c.del||0)-(readMarks.get(String(c.id))||0))}
function chatCard(c){
 const m=c.last||{},name=c.name||(c.username?'@'+c.username:'ID '+c.id),badge=unread(c);
 return '<button class="row" data-chat="'+esc(c.id)+'">'+avatar(name,c.id,'/api/avatar?id='+encodeURIComponent(c.id)+au())+
  '<span class="rm"><span class="rt"><span class="rn">'+esc(name)+'</span><span class="rd">'+(m.ts?fmtT(m.ts):'')+'</span></span>'+
  '<span class="rl'+(m.d?' del':'')+'">'+(badge?'<span class="bdg" aria-label="Новых удалённых сообщений '+badge+'">'+badge+'</span>':'')+
   (m.d?icon('trash',13)+' Удалено':(m.o?'<span class="mine">Вы · </span>':'')+esc(lastText(m)))+'</span></span></button>'
}
function renderChatList(){
 $('chat-filters').hidden=!CHATS?.length;
 $('history-mode').hidden=ME?.preferences?.history!==false;
 const box=$('chats');
 if(!CHATS?.length){
  box.innerHTML=empty('chat','Здесь будут твои чаты',
   ME?.preferences?.history===false?'Запись на паузе. Её можно возобновить в профиле.':
   ME?.connected?'В выбранном чате должно появиться новое сообщение. Старые переписки из Telegram не загружаются.':
   'Добавь Daruv в настройках Telegram и выбери чаты с согласия собеседников.',
   '<button class="btn ghost" data-guide>Как подключить чат</button>');
  return
 }
 box.innerHTML='<div class="chat-stack glass">'+CHATS.map(chatCard).join('')+'</div>'+
  (listBefore?'<button class="btn ghost w pages" id="more-chats">Показать ещё чаты</button>':'');
 if(listBefore)$('more-chats').onclick=()=>loadChats(false,true);
 filterChats()
}
function loadChats(force=false,more=false){
 if(!INIT||ME?.access_required||ME?.offline){historyGate(ME?.expired?401:0);return}
 if(!recentAccess()){historyGate(403);return}
 if(CHAT_FETCH&&!force)return CHAT_FETCH;
 if(more&&!listBefore)return;
 if(!more&&!force&&Date.now()-CHAT_LOADED<15000)return;
 const epoch=++CHAT_EPOCH,moreButton=$('more-chats'),box=$('chats');
 if(moreButton)moreButton.disabled=true;
 if(!CHATS)box.innerHTML='<div class="skeleton" role="status" aria-label="Загрузка чатов"></div>'.repeat(3);
 const cursor=more?'&before='+encodeURIComponent(listBefore):'';
 CHAT_FETCH=api('/api/chats?limit=40'+cursor).then(d=>{
  if(epoch!==CHAT_EPOCH)return;
  if(d.locked||!recentAccess()){historyGate(403);return}
  if(!Array.isArray(d.chats))throw 500;
  CHAT_LOADED=Date.now();
  const combined=more?[...CHATS,...d.chats]:d.chats;
  CHATS=[...new Map(combined.map(c=>[String(c.id),c])).values()];
  listBefore=d.next_before||null;
  renderChatList()
 }).catch(error=>{
  if(epoch!==CHAT_EPOCH)return;
  if([401,403].includes(error)){historyGate(error);return}
  if(CHATS){toast('Не удалось обновить список. Попробуй ещё раз.');return}
  box.innerHTML=empty('signal','Не удалось загрузить','Проверь соединение и попробуй снова.',
                       '<button class="btn ghost" data-reload-chats>Повторить</button>')
 }).finally(()=>{
  if(epoch===CHAT_EPOCH)CHAT_FETCH=null;
  if(moreButton)moreButton.disabled=false
 });
 return CHAT_FETCH
}
function historySearchKey(value){
 return String(value??'').normalize('NFC').toLocaleLowerCase('ru').replace(/ё/g,'е').trim().replace(/\s+/g,' ')
}
function filterChats(){
 const term=historySearchKey($('chat-search').value).replace(/^@/,'');
 const deleted=$('deleted-only').getAttribute('aria-pressed')==='true';
 let count=0;
 $('chats').querySelectorAll('[data-chat]').forEach((row,i)=>{
  const c=CHATS?.[i];if(!c)return;
  row.hidden=!!((deleted&&!c.del)||![c.name,c.username,c.id].some(v=>historySearchKey(v).includes(term)));
  if(!row.hidden)count++
 });
 $('no-chats')?.remove();
 if(!count&&CHATS?.length){
  const message=listBefore?'Среди загруженных чатов совпадений нет. Попробуй показать ещё.':'Ничего не найдено. Измени запрос или фильтр.';
  $('chats').insertAdjacentHTML('afterbegin','<p class="mut" id="no-chats">'+message+'</p>')
 }
}
$('chat-search').oninput=filterChats;
$('deleted-only').onclick=function(){this.setAttribute('aria-pressed',String(this.getAttribute('aria-pressed')!=='true'));filterChats()};
$('reload-list').onclick=async function(){
 this.disabled=true;
 try{const d=await loadMe();if(d&&TAB==='chats')await (CHAT_FETCH||loadChats(true))}
 finally{this.disabled=false}
};

function chatAttachment(id,m){
 if(!m.f)return m.k==='text'?'':'<span class="fl">'+esc(TL[m.k]||'Вложение')+'</span>';
 const src=esc('/api/file?c='+encodeURIComponent(id)+'&m='+encodeURIComponent(m.id)+au());
 if(m.k==='photo'||m.k==='sticker')return '<img decoding="async" loading="lazy" class="'+(m.k==='sticker'?'stk':'snap')+'" src="'+src+'" alt="'+esc(TL[m.k]||'Изображение')+'">';
 if(['video','animation','video_note'].includes(m.k))return '<video src="'+src+'" controls playsinline preload="none"></video>';
 if(['voice','audio'].includes(m.k))return '<audio src="'+src+'" controls preload="none"></audio>';
 return '<a class="fl" download href="'+src+'">Скачать файл</a>'
}
// A lazy photo can change the height of the page after the HTTP response.
// Keep the newest message or the previous page's first row in position,
// but release it as soon as the user scrolls or jumps to a search result.
function settleHistoryMedia(){
 const pin=thread?.pin,box=$('msgs');
 if(!pin)return;
 if(Math.abs(box.scrollTop-pin.scroll)>1){thread.pin=null;return}
 if(pin.row)box.scrollTop+=pin.row.getBoundingClientRect().top-box.getBoundingClientRect().top-pin.offset;
 else box.scrollTop=box.scrollHeight;
 pin.scroll=box.scrollTop
}
for(const name of ['load','loadedmetadata'])$('msgs').addEventListener(name,settleHistoryMedia,true);
$('msgs').addEventListener('error',e=>{
 if(!['IMG','VIDEO','AUDIO'].includes(e.target.tagName))return;
 const text=document.createElement('span');text.className='fl';text.textContent='Вложение недоступно';e.target.replaceWith(text);
 settleHistoryMedia()
},true);
function showMessage(id,m){
 const clock=new Date(m.ts*1000).toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});
 const content=chatAttachment(id,m)+(m.k==='sticker'&&m.f?'':esc(m.t));
 return '<div class="b '+(m.o?'out':'in')+(m.d?' dl':'')+'" data-mid="'+esc(m.id)+'"'+
   (m.t?' data-msg="'+esc(m.t)+'"':'')+'>'+
   (m.d?'<div class="dh">'+icon('trash',12)+' Удалено</div>':'')+
   '<div class="tx">'+content+'</div><span class="mt">'+(m.e?'изм. · ':'')+clock+'</span></div>'
}
function appendPage(messages,more){
 const box=$('msgs'),anchor=box.querySelector('[data-mid]'),before=anchor?.getBoundingClientRect().top;
 if(!more)box.replaceChildren();
 box.querySelector('[data-load-earlier]')?.remove();
 let page='',day='';
 for(const m of messages){
  if(thread.seen.has(m.id))continue;
  thread.seen.add(m.id);
  const label=new Date(m.ts*1000).toLocaleDateString('ru',{day:'numeric',month:'long',year:'numeric'});
  if(day!==label){day=label;page+='<div class="day">'+label+'</div>'}
  page+=showMessage(thread.id,m)
 }
 if(day&&box.firstElementChild?.classList.contains('day')&&box.firstElementChild.textContent===day)box.firstElementChild.remove();
 if(thread.before)page='<button class="btn ghost sm" data-load-earlier>Загрузить предыдущие</button>'+page;
 box.insertAdjacentHTML('afterbegin',page);
 if(!thread.seen.size)box.innerHTML='<div class="day">Сообщений пока нет</div>';
 const back=box.querySelector('[data-load-earlier]');
 if(back)back.onclick=()=>loadThread(true);
 if(more&&anchor)box.scrollTop+=anchor.getBoundingClientRect().top-before;
 else box.scrollTop=box.scrollHeight;
 thread.pin={row:more?anchor:null,offset:more&&anchor?before-box.getBoundingClientRect().top:0,scroll:box.scrollTop};
 if(!$('thread-find').hidden)searchThread(0,true)
}
async function loadThread(more=false){
 if(!thread||thread.inflight||more&&!thread.before)return;
 const current=thread,req=CHAT_REQUEST,button=$('msgs').querySelector('[data-load-earlier]');
 if(button){button.disabled=true;button.textContent='Загружаю…'}
 current.inflight=true;
 try{
  const cursor=more?'&before='+encodeURIComponent(current.before):'';
  const data=await api('/api/chat?id='+encodeURIComponent(current.id)+'&limit=80'+cursor);
  if(thread!==current||req!==CHAT_REQUEST)return;
  if(!recentAccess()){historyGate(403);return}
  current.before=data.next_before||null;
  appendPage(data.messages,more);
  readMarks.set(current.id,current.peer.del||0);
  document.querySelector('[data-chat="'+current.id+'"] .bdg')?.remove()
 }catch(error){
  if(thread!==current||req!==CHAT_REQUEST)return;
  if(error===403||error===401){historyGate(error);return}
  if(more){button.disabled=false;button.textContent='Повторить загрузку';toast('Нет связи');return}
  $('msgs').innerHTML=empty('signal','Не удалось загрузить переписку','Проверь соединение.',
                            '<button id="thread-retry" class="btn ghost">Повторить</button>');
  $('thread-retry').onclick=()=>loadThread()
 }finally{current.inflight=false}
}
function openChat(id){
 id=String(id);
 const c=CHATS?.find(x=>String(x.id)===id);
 if(!c||!recentAccess()){historyGate(403);return}
 CHAT_REQUEST++;
 clearThread();
 thread={peer:c,id,seen:new Set(),before:null,inflight:false,selected:null};
 const name=c.name||(c.username?'@'+c.username:'ID '+id);
 $('vav').innerHTML=avatar(name,id,'/api/avatar?id='+encodeURIComponent(id)+au());
 $('vn').textContent=name;
 $('vs').textContent=c.username?'@'+c.username:'Сохранённая переписка';
 $('peer-open').dataset.peer=id;
 $('msgs').innerHTML='<div class="day" role="status">Загружаю сообщения…</div>';
 $('view').classList.add('on');$('view').setAttribute('aria-hidden','false');
 $('tabs').classList.add('hide');$('tabs').inert=true;$('shell').inert=true;$('mus').inert=true;
 $('back').focus();hap();syncBack();
 return loadThread()
}

function searchThread(shift=0,keep=false){
 if(!thread)return;
 const term=historySearchKey($('thread-query').value);
 let hits=[];
 for(const node of $('msgs').querySelectorAll('[data-msg]')){
  const match=!!term&&historySearchKey(node.dataset.msg).includes(term);
  node.classList.toggle('match',match);
  node.classList.remove('current');
  if(match)hits.push(node)
 }
 const count=hits.length;
 $('thread-prev').disabled=$('thread-next').disabled=count<2;
 if(!term){thread.selected=null;$('thread-hits').textContent='';return}
 if(!count){thread.selected=null;$('thread-hits').textContent='Нет';return}
 let index=hits.indexOf(thread.selected);
 if(index===-1)index=count-1;
 else index=(index+shift+count)%count;
 const active=thread.selected=hits[index];
 active.classList.add('current');
 $('thread-hits').textContent=(index+1)+' / '+count;
 if(!keep){thread.pin=null;active.scrollIntoView({block:'center',behavior:'instant'})}
}
$('show-search').onclick=function(){
 const wrap=$('thread-find');
 wrap.hidden=!wrap.hidden;
 this.setAttribute('aria-expanded',String(!wrap.hidden));
 if(wrap.hidden){$('thread-query').value='';searchThread()}
 else $('thread-query').focus()
};
$('thread-query').oninput=()=>searchThread();
$('thread-query').onkeydown=e=>{
 if(e.key==='Enter'){e.preventDefault();searchThread(-1)}
 if(e.key==='Escape'){e.preventDefault();e.stopPropagation();$('show-search').click()}
};
$('thread-prev').onclick=()=>searchThread(-1);
$('thread-next').onclick=()=>searchThread(1);
