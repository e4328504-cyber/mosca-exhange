(function () {
"use strict";
const API=window.MOSCA_API_BASE||"https://mosca-telegram-api.onrender.com/api",tg=window.Telegram&&window.Telegram.WebApp,initData=tg?tg.initData:"";
const $=id=>document.getElementById(id),fields=["exchange-lname","exchange-fname","exchange-pname","exchange-wallet"];
let side="buy",agreed=false,submitting=false;
async function request(path,options={}){const headers={"Content-Type":"application/json","X-Telegram-Init-Data":initData,...(options.headers||{})};let r;try{r=await fetch(API+path,{...options,headers});}catch(e){throw new Error("Нет связи с сервером обмена. Проверьте подключение и попробуйте ещё раз.");}const raw=await r.text();let d={};try{d=raw?JSON.parse(raw):{};}catch(_){}if(!r.ok)throw new Error(d.detail||("Ошибка сервера ("+r.status+"). "+(raw&&!raw.startsWith("<")?raw.slice(0,180):"Проверьте, что сервер обмена обновлён.")));return d;}
function formMessage(m,error=true){const n=$("exchange-form-message");if(n){n.textContent=m||"";n.style.color=error?"#ffb0a8":"rgba(255,255,255,.72)";}}
function setFieldError(id,m){const i=$(id);if(!i)return;i.classList.toggle("invalid",!!m);const e=i.closest(".floating-field")?.querySelector(".field-error");if(e)e.textContent=m||"";i.setAttribute("aria-invalid",m?"true":"false");}
function sync(i){i.closest(".floating-field")?.classList.toggle("has-value",i.value.trim().length>0);}
function validTron(a){return /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(a);}
function read(){return{amountText:$("exchange-sum")?.value.trim()||"",last_name:$("exchange-lname")?.value.trim()||"",first_name:$("exchange-fname")?.value.trim()||"",middle_name:$("exchange-pname")?.value.trim()||"",wallet:$("exchange-wallet")?.value.trim()||""};}
function validate(show=false){const d=read(),amount=Number(d.amountText.replace(",",".")),amountOk=!!d.amountText&&Number.isFinite(amount)&&amount>0;let namesOk=true;
[["exchange-lname",d.last_name,"Укажите фамилию."],["exchange-fname",d.first_name,"Укажите имя."],["exchange-pname",d.middle_name,"Укажите отчество."]].forEach(([id,v,msg])=>{const ok=!!v;namesOk=namesOk&&ok;if(show)setFieldError(id,ok?"":msg);});
const walletOk=side==="sell"||validTron(d.wallet);if(show&&side==="buy")setFieldError("exchange-wallet",walletOk?"":"Введите корректный TRC-20 адрес: 34 символа, начинается с T.");
const ready=(side==="sell"||amountOk)&&namesOk&&walletOk&&agreed,b=$("exchange-create");if(b){b.disabled=!ready||submitting;b.classList.toggle("active",ready&&!submitting);b.textContent=submitting?"Отправляем…":side==="sell"?"Получить одноразовый кошелёк":"Создать заявку";}
return{valid:ready,amount:amountOk?amount:0,...d};}
window.toggleAgree=function(){agreed=!agreed;$("exchange-checkbox")?.classList.toggle("checked",agreed);$("exchange-agree")?.setAttribute("aria-checked",String(agreed));formMessage("");validate();};
window.switchTab=function(mode){if(!["buy","sell"].includes(mode))return;side=mode;const sumBlock=$("exchange-sum-block");if(sumBlock){const selling=mode==="sell";sumBlock.hidden=selling;sumBlock.style.setProperty("display",selling?"none":"");$("page-exchange")?.classList.toggle("sell-mode",selling);}$("exchange-sum")?.toggleAttribute("required",mode==="buy");$("tab-buy")?.classList.toggle("active",mode==="buy");$("tab-sell")?.classList.toggle("active",mode==="sell");const f=$("exchange-wallet")?.closest(".exchange-field");if(f)f.hidden=mode==="sell";formMessage("");validate();};
window.copySellWallet=async function(){const address=$("success-wallet")?.textContent||"";if(!address)return;try{if(navigator.clipboard&&window.isSecureContext)await navigator.clipboard.writeText(address);else{const t=document.createElement("textarea");t.value=address;t.style.position="fixed";t.style.opacity="0";document.body.append(t);t.select();document.execCommand("copy");t.remove();}const b=document.querySelector("#success-wallet-block button");if(b){b.textContent="Адрес скопирован";setTimeout(()=>b.textContent="Копировать адрес кошелька",1800);}}catch(_){formMessage("Не удалось скопировать адрес. Выделите его и скопируйте вручную.");}};
window.createApplication=async function(){if(submitting)return;const d=validate(true);if(!d.valid){formMessage(!agreed?"Подтвердите согласие с правилами.":"Проверьте заполнение обязательных полей.");const bad=document.querySelector("#page-exchange .exchange-field-input.invalid")||(!d.amountText&&side==="buy"?$("exchange-sum"):null);bad?.focus({preventScroll:false});bad?.scrollIntoView({behavior:"smooth",block:"center"});return;}if(!initData){formMessage("Откройте приложение через Telegram-бота, чтобы подтвердить вашу учётную запись.");return;}
submitting=true;validate();formMessage("");try{const p={side,last_name:d.last_name,first_name:d.first_name,middle_name:d.middle_name};if(side==="buy"){p.amount=d.amount;p.wallet=d.wallet;}const o=await request("/orders",{method:"POST",body:JSON.stringify(p)});$("success-number").textContent="Заявка №"+(o.public_id||o.id);$("success-text").textContent=o.message||"Заявка принята.";const block=$("success-wallet-block");if(o.deposit_wallet){$("success-wallet").textContent=o.deposit_wallet;block.hidden=false;}else{$("success-wallet").textContent="";block.hidden=true;}const title=document.querySelector("#page-success .success-title");if(title)title.textContent=side==="sell"?"ЗАЯВКА СОЗДАНА":"ЗАЯВКА ПРИНЯТА";if(side==="sell"){$("success-number").textContent="Номер заявки на продажу: "+(o.public_id||o.id)+"."; $("success-text").textContent="Ваш кошелёк для перевода указан выше. Необходимо перевести на него USDT (TRC-20). Минимальная сумма — 300 USDT, платежи меньшей суммы обработаны не будут. Максимальная сумма — 100 000 USDT, платежи свыше этой суммы обработаны не будут. Внимание! Если в течение 20 минут вам не пришло сообщение в Боте о зачислении, напишите в поддержку. Время жизни кошелька — 30 минут. Спустя 30 минут кошелёк будет недоступен."}window.showPage("page-success");["exchange-sum",...fields].forEach(id=>{const i=$(id);if(i){i.value="";sync(i);setFieldError(id,"");}});agreed=false;$("exchange-checkbox")?.classList.remove("checked");validate();}catch(e){formMessage(e.message||"Ошибка отправки заявки.");}finally{submitting=false;validate();}};
async function loadRates(){try{const r=await request("/rates");if($("rates-buy"))$("rates-buy").textContent=r.buy+" RUB";if($("rates-sell"))$("rates-sell").textContent=r.sell+" RUB";}catch(_){if($("rates-buy"))$("rates-buy").textContent="Уточняйте у оператора";if($("rates-sell"))$("rates-sell").textContent="Уточняйте у оператора";}}
async function renderOrders(){
const p=$("page-orders"),o=p?.querySelector(".stub-text");if(!p||!o)return;
o.className="orders-list";o.textContent="Загружаем…";
try{
const list=await request("/orders");o.replaceChildren();
if(!list.length){o.className="stub-text";o.textContent="У вас пока нет заявок.";return;}
const grouped=new Map();
list.sort((a,b)=>b.created_at-a.created_at).forEach(x=>{const date=new Date(x.created_at*1000);const key=date.toLocaleDateString("ru-RU",{year:"numeric",month:"2-digit",day:"2-digit"});if(!grouped.has(key))grouped.set(key,{date,items:[]});grouped.get(key).items.push(x);});
for(const group of grouped.values()){
const heading=document.createElement("div");heading.className="orders-date";heading.textContent=group.date.toLocaleDateString("ru-RU",{weekday:"long",day:"numeric",month:"long"});o.append(heading);
for(const x of group.items){
const item=document.createElement("article");item.className="order-card";
const icon=document.createElement("div");icon.className="order-icon";
icon.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3.8h7l4 4v12.4H7z"/><path d="M14 3.8v4h4M9.5 12h6M9.5 15.5h6"/></svg>';
const body=document.createElement("div");body.className="order-card-body";
const status=document.createElement("strong");status.className="order-status";
const sideName=x.side==="sell"?"продажу":"покупку";
const statusText={new:"в обработке",processing:"в обработке",completed:"выполнена",cancelled:"отклонена"}[x.status]||"принята";
status.textContent=x.status==="cancelled"?"Заявка отклонена":x.status==="completed"?"Заявка выполнена":"Заявка на "+sideName+" "+statusText;
const number=document.createElement("div");number.className="order-number";number.textContent="Номер заявки: "+(x.public_id||x.id);
body.append(status,number);
if(x.side==="sell"&&x.wallet){const wallet=document.createElement("div");wallet.className="order-wallet";wallet.textContent="Адрес кошелька: "+x.wallet;body.append(wallet);}
item.append(icon,body);o.append(item);
}
}
}catch(e){o.className="stub-text";o.textContent=e.message;}
}
const original=window.showPage;window.showPage=function(id){original(id);if(id==="page-orders")renderOrders();if(id==="page-rates")loadRates();if(id==="page-exchange")validate();};
[ "exchange-sum",...fields].forEach(id=>{const i=$(id);if(!i)return;i.addEventListener("input",()=>{sync(i);setFieldError(id,"");formMessage("");validate();});i.addEventListener("focus",()=>setTimeout(()=>{if(document.activeElement===i)i.scrollIntoView({behavior:"smooth",block:"center"});},220));i.addEventListener("blur",()=>sync(i));sync(i);});
$("exchange-agree")?.setAttribute("role","checkbox");$("exchange-agree")?.setAttribute("aria-checked","false");$("exchange-agree")?.setAttribute("tabindex","0");$("exchange-agree")?.addEventListener("keydown",e=>{if(e.key===" "||e.key==="Enter"){e.preventDefault();window.toggleAgree();}});
const sum=$("exchange-sum");sum?.addEventListener("input",()=>{const v=sum.value.replace(/[^0-9.,]/g,"").replace(/([.,].*)[.,]/g,"$1");if(v!==sum.value)sum.value=v;validate();});
setInterval(()=>{if($("page-rates")?.classList.contains("active"))loadRates();},60000);validate();loadRates();
})();