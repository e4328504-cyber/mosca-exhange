// MOSCA Mini App API integration. Configure window.MOSCA_API_BASE when API is hosted separately.
(function(){
  const API=window.MOSCA_API_BASE||"/api";
  let side="buy",agreed=false;
  const tg=window.Telegram&&window.Telegram.WebApp;
  const initData=tg?tg.initData:"";
  async function request(path,options={}){
    const headers={"Content-Type":"application/json","X-Telegram-Init-Data":initData,...(options.headers||{})};
    const r=await fetch(API+path,{...options,headers});
    const data=await r.json().catch(()=>({detail:"Unexpected server response"}));
    if(!r.ok) throw new Error(data.detail||"API error");
    return data;
  }
  window.switchTab=function(mode){
    side=mode;
    document.getElementById("tab-buy").classList.toggle("active",mode==="buy");
    document.getElementById("tab-sell").classList.toggle("active",mode==="sell");
    const sum=document.querySelector(".exchange-sum");
    const walletField=document.getElementById("exchange-wallet")?.closest(".exchange-field");
    const label=document.querySelector(".exchange-sum-label");
    const btn=document.getElementById("exchange-create");
    if(sum) sum.style.display=mode==="buy"?"block":"none";
    if(walletField) walletField.style.display=mode==="buy"?"block":"none";
    if(label) label.textContent="Введите сумму в рублях";
    if(btn){
      const ready=!!(
        document.getElementById("exchange-sum").value.trim() &&
        document.getElementById("exchange-lname").value.trim() &&
        document.getElementById("exchange-fname").value.trim() &&
        document.getElementById("exchange-pname").value.trim() &&
        document.getElementById("exchange-wallet").value.trim() &&
        agreed
      );
      btn.textContent=mode==="buy"?"Создать заявку":"Получить одноразовый кошелек";
      btn.disabled=mode==="sell"||!ready;
      btn.classList.toggle("active",mode==="buy"&&ready);
    }
  };
  window.createApplication=async function(){
    const btn=document.getElementById("exchange-create");
    const wallet=document.getElementById("exchange-wallet").value.trim();
    const amount=Number(document.getElementById("exchange-sum").value.trim().replace(",","."));
    const last_name=document.getElementById("exchange-lname").value.trim();
    const first_name=document.getElementById("exchange-fname").value.trim();
    const middle_name=document.getElementById("exchange-pname").value.trim();
    if(!agreed){alert("Подтвердите согласие с правилами.");return;}
    if(!Number.isFinite(amount)||amount<=0){alert("Введите корректную сумму.");return;}
    if(!wallet.startsWith("T")||wallet.length!==34){alert("Проверьте TRC-20 адрес: ожидается 34 символа и начало на T.");return;}
    if(!initData){alert("Откройте Mini App через Telegram-бота. Авторизация Telegram не найдена.");return;}
    btn.disabled=true;btn.textContent="Отправляем…";
    try{
      const order=await request("/orders",{method:"POST",body:JSON.stringify({side,amount,last_name,first_name,middle_name,wallet})});
      document.getElementById("success-number").textContent="Заявка №"+order.id;
      document.getElementById("success-text").textContent=order.message;
      document.querySelector(".success-title").textContent="ЗАЯВКА ПРИНЯТА";
      showPage("page-success");
      document.getElementById("exchange-sum").value="";
    }catch(e){alert(e.message);}
    finally{btn.disabled=false;btn.textContent="Создать заявку";}
  };
  window.loadRates=async function(){
    try{
      const r=await request("/rates");
      document.getElementById("rates-buy").textContent=r.buy+" RUB";
      document.getElementById("rates-sell").textContent=r.sell+" RUB";
      const stamp=document.getElementById("rates-updated");
      if(stamp) stamp.textContent="Последнее изменение курса: "+new Date(r.updated_at*1000).toLocaleString("ru-RU");
    }catch(e){
      document.getElementById("rates-buy").textContent="Уточняйте у оператора";
      document.getElementById("rates-sell").textContent="Уточняйте у оператора";
    }
  };
  const oldShow=window.showPage;
  window.showPage=function(id){
    oldShow(id);
    if(id==="page-orders") renderOrders();
  };
  async function renderOrders(){
    const page=document.getElementById("page-orders");
    const title=page.querySelector(".stub-title"),sub=page.querySelector(".stub-text");
    title.textContent="МОИ ЗАЯВКИ";sub.textContent="Загружаем…";
    try{
      const orders=await request("/orders");
      sub.innerHTML=orders.length?orders.map(o=>'<div style="padding:12px 0;border-bottom:1px solid #ffffff30;text-align:left"><b>№'+o.id+'</b> · '+(o.side==="buy"?"Покупка":"Продажа")+' · '+o.amount+'<br><small>'+o.status+' · '+new Date(o.created_at*1000).toLocaleString("ru-RU")+'</small></div>').join(""):"У вас пока нет заявок.";
    }catch(e){sub.textContent=e.message;}
  }
  const agreement=document.getElementById("exchange-agree");
  if(agreement){
    agreement.addEventListener("click",()=>{agreed=!agreed;});
  }
  loadRates();
  window.setInterval(loadRates,60000);
})();