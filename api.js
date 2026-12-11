(function () {
"use strict";
const API=window.MOSCA_API_BASE||"https://mosca-telegram-api.onrender.com/api",tg=window.Telegram&&window.Telegram.WebApp,initData=tg?tg.initData:"";
const $=id=>document.getElementById(id),fields=["exchange-lname","exchange-fname","exchange-pname","exchange-wallet"];
let side="buy",agreed=false,submitting=false;
async function request(path,options={}){const {timeoutMs=20000,...fetchOptions}=options;const headers={"Content-Type":"application/json","X-Telegram-Init-Data":initData,...(fetchOptions.headers||{})};const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),timeoutMs);try{const r=await fetch(API+path,{...fetchOptions,headers,signal:controller.signal});const raw=await r.text();let d={};try{d=raw?JSON.parse(raw):{};}catch(_){}if(!r.ok){const error=new Error(d.detail||("Ошибка сервера ("+r.status+"). "+(raw&&!raw.startsWith("<")?raw.slice(0,180):"Проверьте, что сервер обмена обновлён.")));error.isApiResponse=true;throw error;}return d;}catch(e){if(e&&e.name==="AbortError")throw new Error("Сервер отвечает слишком долго. Нажмите кнопку ещё раз: повтор не создаст вторую заявку.");if(e&&e.isApiResponse)throw e;throw new Error("Нет связи с сервером обмена. Проверьте подключение и попробуйте ещё раз.");}finally{clearTimeout(timer);}}
function formMessage(m,error=true){const n=$("exchange-form-message");if(n){n.textContent=m||"";n.style.color=error?"#ffb0a8":"rgba(255,255,255,.72)";}}
function setFieldError(id,m){const i=$(id);if(!i)return;i.classList.toggle("invalid",!!m);const e=i.closest(".floating-field")?.querySelector(".field-error");if(e)e.textContent=m||"";i.setAttribute("aria-invalid",m?"true":"false");}
function sync(i){i.closest(".floating-field")?.classList.toggle("has-value",i.value.trim().length>0);}
function validTron(a){return /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(a);}
function read(){return{amountText:$("exchange-sum")?.value.trim()||"",last_name:$("exchange-lname")?.value.trim()||"",first_name:$("exchange-fname")?.value.trim()||"",middle_name:$("exchange-pname")?.value.trim()||"",wallet:$("exchange-wallet")?.value.trim()||""};}
function validate(show=false){const d=read(),amount=Number(d.amountText.replace(",",".")),amountOk=!!d.amountText&&Number.isFinite(amount)&&amount>0;let namesOk=true;
[["exchange-lname",d.last_name,"Укажите фамилию."],["exchange-fname",d.first_name,"Укажите имя."],["exchange-pname",d.middle_name,""]].forEach(([id,v,msg])=>{const ok=id==="exchange-pname"||!!v;namesOk=namesOk&&ok;if(show)setFieldError(id,ok?"":msg);});
const walletOk=side==="sell"||validTron(d.wallet);if(show&&side==="buy")setFieldError("exchange-wallet",walletOk?"":"Введите корректный TRC-20 адрес: 34 символа, начинается с T.");
const ready=(side==="sell"||amountOk)&&namesOk&&walletOk&&agreed,b=$("exchange-create");if(b){b.disabled=submitting;b.style.pointerEvents="auto";b.classList.toggle("active",ready&&!submitting);b.textContent=submitting?"Получаем кошелёк…":side==="sell"?"Получить одноразовый кошелёк":"Создать заявку";b.setAttribute("aria-busy",String(submitting));}["exchange-lname","exchange-fname","exchange-pname","exchange-wallet","exchange-sum","tab-buy","tab-sell"].forEach(id=>{const el=$(id);if(el)el.disabled=submitting;});const agree=$("exchange-agree");if(agree){agree.setAttribute("aria-disabled",String(submitting));agree.style.pointerEvents=submitting?"none":"";}
return{valid:ready,amount:amountOk?amount:0,...d};}
window.toggleAgree=function(){agreed=!agreed;$("exchange-checkbox")?.classList.toggle("checked",agreed);$("exchange-agree")?.setAttribute("aria-checked",String(agreed));formMessage("");validate();};
window.switchTab=function(mode){if(!["buy","sell"].includes(mode))return;side=mode;const sumBlock=$("exchange-sum-block");if(sumBlock){const selling=mode==="sell";sumBlock.hidden=selling;sumBlock.style.setProperty("display",selling?"none":"");$("page-exchange")?.classList.toggle("sell-mode",selling);}$("exchange-sum")?.toggleAttribute("required",mode==="buy");$("tab-buy")?.classList.toggle("active",mode==="buy");$("tab-sell")?.classList.toggle("active",mode==="sell");const f=$("exchange-wallet")?.closest(".exchange-field");if(f)f.hidden=mode==="sell";formMessage("");validate();};
window.copySellWallet=async function(button){
const address=($("success-wallet")?.textContent||"").trim();
if(!address){formMessage("Адрес кошелька пока недоступен.");return;}
const btn=button||document.getElementById("success-copy-wallet");
const original=btn?.textContent||"Копировать адрес кошелька";
const copied=()=>{if(btn){btn.textContent="Адрес скопирован";btn.disabled=true;setTimeout(()=>{btn.textContent=original;btn.disabled=false;},1800);}};
try{
  const t=document.createElement("textarea");
  t.value=address;t.setAttribute("readonly","");
  t.style.position="fixed";t.style.left="-9999px";t.style.top="0";t.style.opacity="0";
  document.body.appendChild(t);t.focus();t.select();t.setSelectionRange(0,t.value.length);
  let ok=false;
  try{ok=document.execCommand("copy");}catch(_){}
  t.remove();
  if(!ok&&navigator.clipboard&&typeof navigator.clipboard.writeText==="function"){
    await navigator.clipboard.writeText(address);ok=true;
  }
  if(!ok)throw new Error("clipboard unavailable");
  copied();formMessage("Адрес скопирован.",false);
}catch(_){
  formMessage("Не удалось скопировать автоматически. Нажмите и удерживайте адрес, чтобы скопировать его вручную.");
}
};
function sellRequestKey(payload){const storageKey="mosca_sell_pending_request";const fingerprint=JSON.stringify({last_name:payload.last_name,first_name:payload.first_name,middle_name:payload.middle_name});try{const saved=JSON.parse(sessionStorage.getItem(storageKey)||"null");if(saved&&saved.fingerprint===fingerprint&&saved.key)return saved.key;}catch(_){}let key;if(window.crypto&&typeof window.crypto.randomUUID==="function")key=window.crypto.randomUUID();else key="mosca-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2)+Math.random().toString(36).slice(2);try{sessionStorage.setItem(storageKey,JSON.stringify({fingerprint,key}));}catch(_){}return key;}
function clearSellRequestKey(){try{sessionStorage.removeItem("mosca_sell_pending_request");}catch(_){}}
window.createApplication=async function(){if(submitting)return;const d=validate(true);if(!d.valid){formMessage(!agreed?"Подтвердите согласие с правилами.":"Проверьте заполнение обязательных полей.");const bad=document.querySelector("#page-exchange .exchange-field-input.invalid")||(!d.amountText&&side==="buy"?$("exchange-sum"):null);bad?.focus({preventScroll:false});bad?.scrollIntoView({behavior:"smooth",block:"center"});return;}if(!initData && side!=="sell"){formMessage("Откройте приложение через Telegram-бота, чтобы подтвердить вашу учётную запись.");return;}
submitting=true;validate();formMessage("");try{const p={side,last_name:d.last_name,first_name:d.first_name,middle_name:d.middle_name};if(side==="buy"){p.amount=d.amount;p.wallet=d.wallet;}else{p.request_key=sellRequestKey(p);}const o=await request("/orders",{method:"POST",body:JSON.stringify(p),timeoutMs:20000});if(side==="sell")clearSellRequestKey();$("success-number").textContent="Заявка №"+(o.public_id||o.id);$("success-text").textContent=o.message||"Заявка принята.";const block=$("success-wallet-block");if(o.deposit_wallet){$("success-wallet").textContent=o.deposit_wallet;block.hidden=false;}else{$("success-wallet").textContent="";block.hidden=true;}const title=document.querySelector("#page-success .success-title");if(title)title.textContent=side==="sell"?"ЗАЯВКА СОЗДАНА":"Заявка принята";$("page-success")?.classList.toggle("sell-success",side==="sell");if(side==="sell"){$("success-number").textContent="Номер заявки на продажу: "+(o.public_id||o.id)+".";if(o.status==="awaiting_wallet"||!o.deposit_wallet){$("success-text").innerHTML="<p>Заявка зарегистрирована.</p><p>Одноразовый кошелёк сейчас подготавливается оператором.</p><p><strong>Не отправляйте USDT, пока не получите адрес кошелька.</strong></p><p>Адрес будет отправлен вам сообщением в Telegram.</p>";}else{$("success-text").innerHTML="<p>Ваш кошелек для перевода указан выше. Необходимо перевести на него USDT (TRC-20)</p><p>Минимальная сумма 300 USDT, платежи меньшей этой суммы обработаны не будут.</p><p>Максимальная сумма 100 000 USDT, платежи больше этой суммы обработаны не будут.</p><div class=\"sell-warning\"><p>Внимание!</p><p>Если в течение 20 минут вам не пришло сообщение в Боте о зачислении, напишите в поддержку.</p><p>Время жизни кошелька 30 минут. Спустя 30 минут кошелёк будет недоступен.</p></div>";}}window.showPage("page-success");["exchange-sum",...fields].forEach(id=>{const i=$(id);if(i){i.value="";sync(i);setFieldError(id,"");}});agreed=false;$("exchange-checkbox")?.classList.remove("checked");validate();}catch(e){formMessage(e.message||"Ошибка отправки заявки.");}finally{submitting=false;validate();}};
async function loadRates(){const status=$("rates-updated");try{const r=await request("/rates");if($("rates-buy"))$("rates-buy").textContent=r.buy+" RUB";if($("rates-sell"))$("rates-sell").textContent=r.sell+" RUB";if(status){const stamp=Number(r.updated_at);if(stamp>0){const date=new Date(stamp*1000);const age=Math.max(0,Date.now()-stamp*1000);status.textContent="Обновлено: "+date.toLocaleString("ru-RU",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"})+(age>5*60*1000?" · данные могут быть устаревшими":"");status.style.color=age>5*60*1000?"#ffd700":"rgba(255,255,255,.62)";}else{status.textContent="Время обновления пока недоступно";}}}catch(_){if(status){status.textContent="";}if($("rates-buy")?.textContent==="—")$("rates-buy").textContent="Курс временно недоступен";if($("rates-sell")?.textContent==="—")$("rates-sell").textContent="Курс временно недоступен";}}
function renderOrders(){
const p=$("page-orders"),o=p?.querySelector(".stub-text");if(!p||!o)return;
o.className="stub-text";
o.textContent="Пока нет заявок.";
}
const original=window.showPage;window.showPage=function(id){original(id);if(id==="page-orders")renderOrders();if(id==="page-rates")loadRates();if(id==="page-exchange")validate();};
[ "exchange-sum",...fields].forEach(id=>{const i=$(id);if(!i)return;i.addEventListener("input",()=>{sync(i);setFieldError(id,"");formMessage("");validate();});i.addEventListener("focus",()=>setTimeout(()=>{if(document.activeElement===i)i.scrollIntoView({behavior:"smooth",block:"center"});},220));i.addEventListener("blur",()=>sync(i));sync(i);});
$("exchange-agree")?.setAttribute("role","checkbox");$("exchange-agree")?.setAttribute("aria-checked","false");$("exchange-agree")?.setAttribute("tabindex","0");$("exchange-agree")?.addEventListener("keydown",e=>{if(e.key===" "||e.key==="Enter"){e.preventDefault();window.toggleAgree();}});
const sum=$("exchange-sum");sum?.addEventListener("input",()=>{const v=sum.value.replace(/[^0-9.,]/g,"").replace(/([.,].*)[.,]/g,"$1");if(v!==sum.value)sum.value=v;validate();});
setInterval(()=>{if($("page-rates")?.classList.contains("active"))loadRates();},60000);validate();loadRates();
})();