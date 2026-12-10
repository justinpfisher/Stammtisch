/* Lightweight optional filtering of already-public cards; no votes, accounts or analytics. */
const cards=[...document.querySelectorAll('.annal-stream .annal-entry[data-annals-category]')];
const stream=document.querySelector('.annal-stream');
const desktop=window.matchMedia('(min-width:1000px)');
function arrangeCards(){
  if(!stream||!desktop.matches)return;
  // Sparse grid placement preserves start order and leaves keyboard/DOM order untouched.
  const heights=cards.filter(card=>!card.hidden).map(card=>[card,card.getBoundingClientRect().height]);
  for(const [card,height] of heights)card.style.setProperty('--annal-rows',String(Math.ceil((height+18)/2)));
  stream.classList.toggle('is-staggered',heights.length>0);
}
if(stream&&typeof ResizeObserver==='function'){
  const changes=new ResizeObserver(arrangeCards);
  for(const card of cards)changes.observe(card);
  desktop.addEventListener('change',arrangeCards);
  arrangeCards();
}
const filters=[...document.querySelectorAll('.annal-collections [data-annals-filter]')];
const miscellanyIntro=document.getElementById('annal-miscellany-intro');
const status=document.getElementById('annal-result-count');
if(cards.length && filters.length && status){
  const allowed=new Set(['all',...cards.map(card=>card.dataset.annalsCategory)]);
  const fromHash=()=>{
    const value=location.hash.startsWith('#collection-')
      ? location.hash.slice('#collection-'.length).replaceAll('-','_'):'all';
    return allowed.has(value)?value:'all';
  };
  const activate=category=>{
    const value=allowed.has(category)?category:'all';
    if(miscellanyIntro)miscellanyIntro.hidden=value!=='miscellany';
    let shown=0;
    for(const card of cards){
      const visible=value==='all'||card.dataset.annalsCategory===value;
      card.hidden=!visible;
      if(visible)shown++;
    }
    for(const link of filters){
      if(link.dataset.annalsFilter===value)link.setAttribute('aria-current','true');
      else link.removeAttribute('aria-current');
    }
    if(typeof ResizeObserver==='function')arrangeCards();
    const plural=shown===1?'entry':'entries';
    status.textContent=shown+' '+plural+' shown · Newest first';
  };
  for(const link of filters){
    link.addEventListener('click',event=>{
      event.preventDefault();
      history.replaceState(null,'',link.getAttribute('href'));
      activate(link.dataset.annalsFilter);
      const destination=link.dataset.annalsFilter==='miscellany' && miscellanyIntro && !miscellanyIntro.hidden
        ? miscellanyIntro : document.getElementById('annals-entries');
      destination?.scrollIntoView({block:'start'});
    });
  }
  window.addEventListener('hashchange',()=>activate(fromHash()));
  activate(fromHash());
}
