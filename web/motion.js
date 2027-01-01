/* Each icon has a 24-frame Blender take. Idle pages have no running canvas loop. */
function initProps(){
 if(lite()||typeof IntersectionObserver==='undefined')return;
 const stills=Array.from(document.querySelectorAll('.shortcuts .object, #promo .object'));
 const src='/props.webp';
 const prepared=new WeakSet();
 let startup=false;
 function play(img,index){
  if(lite()||document.hidden||TAB!=='home'||$('ov').firstChild||!img.isConnected||img.hidden)return;
  if(!spriteReady(src))return;
  const atlas=spriteCache[src],size=atlas.naturalWidth/8;
  if(size<=0||atlas.naturalHeight!==size*12)return;
  const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
  if(!ctx)return;
  canvas.className='object';canvas.setAttribute('aria-hidden','true');
  canvas.width=canvas.height=size;
  img.hidden=true;img.after(canvas);
  let frame=-1;
  const start=performance.now();
  function reset(){
   img.hidden=false;
   canvas.remove()
  }
  function draw(now){
   const current=Math.floor(Math.max(0,now-start)/38);
   if(current>=24||lite()||document.hidden||TAB!=='home'||$('ov').firstChild||!canvas.isConnected){
    reset();return
   }
   if(current!==frame){
    frame=current;
    const x=(frame%8)*size,y=(3*index+Math.floor(frame/8))*size;
    ctx.clearRect(0,0,size,size);
    ctx.drawImage(atlas,x,y,size,size,0,0,size,size)
   }
   requestAnimationFrame(draw)
  }
  draw(start)
 }
 const nearby=new IntersectionObserver(entries=>{
  for(const entry of entries){
   if(!entry.isIntersecting)continue;
   const img=entry.target;
   nearby.unobserve(img);
   const i=stills.indexOf(img);
   if(i<0||prepared.has(img))continue;
   prepared.add(img);
   if(!startup){spriteReady(src);startup=true}
   const run=()=>setTimeout(()=>play(img,i),i<3?850+i*140:0);
   if(spriteReady(src))run();
   else spriteCache[src].addEventListener('load',run,{once:true})
  }
 },{threshold:.6});
 stills.forEach((img,i)=>{
  nearby.observe(img);
  img.parentElement.addEventListener('pointerenter',event=>{
   if(event.pointerType==='mouse')play(img,i)
  });
  img.parentElement.addEventListener('focusin',()=>{if(img.parentElement.matches(':focus-visible'))play(img,i)})
 })
}
