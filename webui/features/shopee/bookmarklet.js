(()=>{
  const ids=[];
  const add=s=>{(String(s||'').match(/susercontent\.com\/file\/[A-Za-z0-9_-]+/g)||[]).forEach(m=>{const id=m.split('/file/')[1].replace(/_tn$/,'');if(!ids.includes(id))ids.push(id);});};
  window.scrollTo(0,0);
  document.querySelectorAll('img,source,picture,div').forEach(e=>{
    const r=e.getBoundingClientRect();
    if(r.top>window.innerHeight*1.2||r.width<30)return;
    add(e.currentSrc||e.src);add(e.srcset);add(getComputedStyle(e).backgroundImage);
  });
  let desc='';
  for(const el of document.querySelectorAll('h2,h3,div,section')){
    if(el.childElementCount===0&&/^(รายละเอียดสินค้า|Product Description)$/.test(el.textContent.trim())){
      const box=el.parentElement&&el.parentElement.nextElementSibling||el.nextElementSibling;
      desc=(box?box.innerText:'').trim();if(desc)break;
    }
  }
  const top=document.body.innerText.slice(0,3000);
  const price=(top.match(/฿\s?([\d,]+(?:\.\d+)?)/)||[])[1]||'';
  const title=(document.querySelector('h1')||{}).innerText||document.title.replace(/\s*\|\s*Shopee.*$/,'');
  const data=JSON.stringify({title:title.trim(),price,description:desc.slice(0,3000),images:ids.slice(0,12).map(i=>'https://down-th.img.susercontent.com/file/'+i),url:location.href.split('?')[0]});
  navigator.clipboard.writeText(data).then(()=>alert('คัดลอกข้อมูลสินค้าแล้ว ('+Math.min(ids.length,12)+' รูป)\nไปวางในช่อง "วางข้อมูลสินค้า" ที่หน้า MoneyPrinterTurbo'),()=>prompt('คัดลอกข้อความนี้ไปวาง:',data));
})();
