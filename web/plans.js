/* Only the server can confirm Plus. A paid invoice is a reason to check again. */
let PAYING=false, paymentCheck=0, awaitingPlus=false, paymentTarget=null;
function plusAvailable(){
 return ['active','forever'].includes(ME?.plus?.state)
}
function paymentButtons(locked){
 PAYING=locked;
 for(const button of document.querySelectorAll('[data-buy]'))button.disabled=locked||awaitingPlus||!!ME?.payment_pending
}
function liveOffer(){
 const deal=ME?.return_offer;
 return !plusAvailable()&&Number.isSafeInteger(deal?.base)&&deal.price===ME?.prices?.['30d']&&
  deal.base>deal.price&&Number.isSafeInteger(deal.expires)&&deal.expires*1000>Date.now()?deal:null
}
function showPlans(){
 if(ME?.plus?.state==='forever'){
  sheet(sheetTitle('Plus навсегда')+'<p class="mut">Все возможности уже открыты. Доплачивать не нужно.</p><button class="btn w" data-close>Готово</button>');return
 }
 const prices=ME?.prices;
 if(!INIT||ME?.access_required||ME?.expired){
  sheet(sheetTitle('Daruv Plus')+
   '<p class="mut">'+(ME?.expired?'Открой Mini App заново из Telegram.':ME?.access_required?'Открой магазин в боте. Там можно проверить доступ и цены.':'История чатов, перевод и расшифровка голосовых доступны в Telegram.')+'</p>'+
   '<button class="btn w" data-openbot="shop">Открыть бота</button>');return
 }
 if(!prices){
  sheet(sheetTitle('Daruv Plus')+'<p class="mut" id="plans-loading" role="status">Загружаем тарифы…</p><button class="btn w ghost" data-pay hidden>Повторить</button>');
  const loading=$('plans-loading');
  loadMe().then(d=>{
   if(!loading.isConnected)return;
   if(d?.prices||d?.access_required||ME?.expired){showPlans();return}
   loading.textContent='Не удалось загрузить тарифы. Проверь подключение.';
   loading.nextElementSibling.hidden=false
  });
  return
 }
 post('/api/shop/open',{}).catch(()=>{});
 const save=Math.min(99,Math.round(100*(30*prices['7d']-7*prices['30d'])/(30*prices['7d'])));
 function row(k,title,sub,hit){
  const price=prices[k];
  if(!Number.isSafeInteger(price)||price<1)return '';
  return '<button class="plan glass'+(hit?' hit':'')+'" data-buy="'+k+'" data-price="'+price+'"'+(PAYING||awaitingPlus||ME.payment_pending?' disabled':'')+'><span><b>'+title+'</b><span class="mut">'+sub+'</span></span><span class="pr">'+price.toLocaleString('ru')+' ★</span></button>'
 }
 const eligible=ME.trial_eligible&&!plusAvailable();
 const deal=liveOffer(),special=!!deal;
 if(ME.return_offer&&!deal&&ME.return_offer.expires*1000<=Date.now()){
  sheet(sheetTitle('Daruv Plus')+'<p class="mut">Срок скидки закончился. Проверь актуальные цены перед покупкой.</p><button class="btn w" id="reload-plans">Обновить цены</button>');
  $('reload-plans').onclick=()=>loadMe().then(()=>showPlans());return
 }
 const until=special?new Date(deal.expires*1000).toLocaleString('ru',{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'}):'';
 const offer=special?'<section class="trial return-price"><b>'+icon('shine',20)+'С возвращением!</b><p>30 дней за <strong>'+deal.price+' ★</strong> вместо '+deal.base+' ★. Персональная цена до '+esc(until)+' по твоему времени.'+(eligible?' Скидка и бесплатная неделя не суммируются.':'')+'</p></section>':'';
 const trial=eligible?
  '<section class="trial"><b>'+icon('shine',20)+'7 дней бесплатно</b><p>Пробная неделя начнётся после первого подключения к чатам. Карта не нужна.</p><button class="btn w" data-openbot="connect">Подключить чаты</button></section>':
  ME.plus?.trial&&plusAvailable()?'<p class="mut">Пробный доступ до '+new Date(ME.plus.until*1000).toLocaleDateString('ru',{day:'numeric',month:'long'})+'. При продлении оставшееся время сохранится.</p>':'';
 const rows=row('7d','7 дней','Короткий доступ')+
  row('30d','30 дней',special?'Экономия '+(deal.base-deal.price)+' ★':save>0?'На '+save+'% дешевле в день, чем на неделю':'На месяц',special||(!eligible&&save>0))+
  row('unlimited','Навсегда','Без ограничения по сроку');
 sheet(sheetTitle('Daruv Plus')+
  '<p class="mut">История чатов, перевод, расшифровка голосовых и загрузки без дневного лимита.</p>'+
  trial+offer+
  '<div class="plan-stack">'+(rows||'<p class="notice">Тарифы временно недоступны</p>')+'</div>'+
  '<p class="private-tip">Разовый платёж звёздами Telegram. Автопродления нет. После окончания Plus остаются базовые команды.</p>'+
  '<div class="plan-actions">'+
  '<p id="pay-state" role="status"'+(awaitingPlus||ME.payment_pending?'':' hidden')+'>Платёж обрабатывается. Не плати повторно. Проверить покупку можно в /paysupport.</p>'+
  '<button class="btn ghost w" id="check-payment"'+(awaitingPlus||ME.payment_pending?'':' hidden')+'>Проверить оплату</button>'+
  (!special&&ME.return_reminder?'<button class="link-button" data-openbot="return">'+(ME.return_reminder==='on'?'Управлять напоминанием о скидке':'Напоминание о скидке')+'</button>':'')+
  (ME.feedback_reasons?'<button class="link-button" data-feedback-open>Оставить отзыв о Plus</button>':'')+
  '</div>');
 $('check-payment').onclick=async function(){
  this.disabled=true;
  const refreshed=await loadMe();
  if(!this.isConnected)return;
  this.disabled=false;
  if(!refreshed?.id||refreshed.offline){paymentState('Не удалось проверить статус. Попробуй позже.');return}
  if(!awaitingPlus&&!refreshed.payment_pending){showPlans();return}
  paymentState('Ожидаем подтверждение. Не плати повторно. Помощь в /paysupport.')
 }
}
function paymentState(text){
 const note=$('pay-state');
 if(note){note.hidden=false;note.textContent=text}
 toast(text)
}
// Every successful profile refresh can settle a late confirmation. A trial or
// referral bonus alone never confirms a Stars payment.
function checkServerPayment(data){
 if(!awaitingPlus||!paymentTarget||!data?.id||data.offline)return;
 const target=paymentTarget;
 const otherAccount=target.id!==data.id;
 if(!otherAccount){
  if(data.payment_pending||!(data.paid_total>target.total))return;
  const p=data.plus;
  if(!(p?.state==='forever'||(p?.state==='active'&&p.until>target.until)))return
 }
 paymentTarget=null;paymentCheck++;awaitingPlus=false;paymentButtons(false);
 if($('pay-state'))closeSheet();
 if(!otherAccount){
  try{tg.HapticFeedback.notificationOccurred('success')}catch{}
  toast('Plus подключён')
 }
}
function verifyPayment(target){
 const token=++paymentCheck;
 paymentTarget=target;
 const refresh=$('check-payment');if(refresh)refresh.hidden=false;
 const delays=[450,1000,2000,3500,6000,10000,16000,25000];
 async function poll(){
  if(token!==paymentCheck)return;
  const data=await loadMe();
  if(token!==paymentCheck)return;
  if(!delays.length||data?.access_required||ME?.expired){
   paymentState('Статус пока не обновился. Проверь /paysupport перед новой оплатой.');return
  }
  setTimeout(poll,delays.shift())
 }
 setTimeout(poll,delays.shift())
}
async function buy(plan){
 if(PAYING||awaitingPlus||ME?.payment_pending)return;
 if(!tg?.openInvoice||!INIT||tg.isVersionAtLeast&&!tg.isVersionAtLeast('6.1')){
  toast('Обнови Telegram, чтобы оплатить');return
 }
 const screen=$('pay-state');
 if(!screen||!['7d','30d','unlimited'].includes(plan))return;
 const price=Number(document.querySelector('[data-buy="'+plan+'"]')?.dataset.price);
 if(!Number.isSafeInteger(price)||price<1){toast('Обнови тарифы');return}
 const target={id:ME?.id,until:Number(ME?.plus?.until)||0,total:Number(ME?.paid_total)||0};
 paymentButtons(true);toast('Открываю оплату…');
 try{
  const {link}=await post('/api/invoice',{plan,expected_price:price});
  if(!screen.isConnected){paymentButtons(false);return}
  if(!link)throw new Error('invoice');
  let done=false;
  tg.openInvoice(link,status=>{
   if(done)return;
   done=true;
   if(status==='paid'||status==='pending'){
    awaitingPlus=true;paymentButtons(false);
    if(status==='paid'&&screen.isConnected)closeSheet();
    paymentState(status==='paid'?'Оплачено. Обновляю Plus…':'Платёж обрабатывается. Не плати повторно.');
    verifyPayment(target);return
   }
   paymentButtons(false);
   paymentState(status==='cancelled'?'Оплата отменена':'Оплата не прошла. Можно попробовать ещё раз.')
  })
 }catch(error){
  paymentButtons(false);
  if(!screen.isConnected)return;
  if(error?.status===409||error?.error==='forever'){
   await loadMe();
   if(screen.isConnected){showPlans();toast(error?.error==='payment_pending'?'Прежний платёж уже подтверждается':'Условия обновились. Проверь их перед оплатой.')}
   return
  }
  paymentState(error?.status===429?'Слишком много попыток. Попробуй чуть позже.':
   error?.status===401?'Открой приложение заново из Telegram.':'Не удалось открыть счёт. Проверь соединение и попробуй снова.')
 }
}
