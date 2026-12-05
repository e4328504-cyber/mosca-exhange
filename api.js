// MOSCA Mini App: validated form behaviour and API integration.
(function () {
  "use strict";

  const API = window.MOSCA_API_BASE || "/api";
  const tg = window.Telegram && window.Telegram.WebApp;
  const initData = tg ? tg.initData : "";
  const $ = (id) => document.getElementById(id);
  const fields = ["exchange-lname", "exchange-fname", "exchange-pname", "exchange-wallet"];
  let side = "buy";
  let agreed = false;
  let submitting = false;

  async function request(path, options = {}) {
    const headers = {
      "Content-Type": "application/json",
      "X-Telegram-Init-Data": initData,
      ...(options.headers || {})
    };
    const response = await fetch(API + path, { ...options, headers });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || "Не удалось выполнить запрос. Попробуйте ещё раз.");
    }
    return data;
  }

  function formMessage(message, isError = true) {
    const node = $("exchange-form-message");
    if (!node) return;
    node.textContent = message || "";
    node.style.color = isError ? "#ffb0a8" : "rgba(255,255,255,.72)";
  }

  function setFieldError(id, message) {
    const input = $(id);
    if (!input) return;
    input.classList.toggle("invalid", Boolean(message));
    const error = input.closest(".floating-field")?.querySelector(".field-error");
    if (error) error.textContent = message || "";
    input.setAttribute("aria-invalid", message ? "true" : "false");
  }

  function syncFloatingField(input) {
    const wrapper = input.closest(".floating-field");
    if (wrapper) wrapper.classList.toggle("has-value", input.value.trim().length > 0);
  }

  function validTron(address) {
    return /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(address);
  }

  function readForm() {
    return {
      amountText: $("exchange-sum")?.value.trim() || "",
      last_name: $("exchange-lname")?.value.trim() || "",
      first_name: $("exchange-fname")?.value.trim() || "",
      middle_name: $("exchange-pname")?.value.trim() || "",
      wallet: $("exchange-wallet")?.value.trim() || ""
    };
  }

  function validate(showErrors = false) {
    const data = readForm();
    const amount = Number(data.amountText.replace(",", "."));
    const amountValid = data.amountText !== "" && Number.isFinite(amount) && amount > 0;
    const nameChecks = [
      ["exchange-lname", data.last_name, "Укажите фамилию."],
      ["exchange-fname", data.first_name, "Укажите имя."],
      ["exchange-pname", data.middle_name, "Укажите отчество."]
    ];
    let namesValid = true;
    nameChecks.forEach(([id, value, error]) => {
      const ok = value.length > 0;
      namesValid = namesValid && ok;
      if (showErrors) setFieldError(id, ok ? "" : error);
    });

    const walletValid = validTron(data.wallet);
    if (showErrors) {
      setFieldError("exchange-wallet", walletValid ? "" : "Введите корректный TRC-20 адрес: 34 символа, начинается с T.");
    }
    const buyReady = amountValid && namesValid && walletValid && agreed;
    const button = $("exchange-create");
    if (button) {
      button.disabled = !buyReady || side !== "buy" || submitting;
      button.classList.toggle("active", buyReady && side === "buy" && !submitting);
      button.textContent = submitting ? "Отправляем…" : "Создать заявку";
    }
    return { valid: amountValid && namesValid && walletValid && agreed, amount, ...data };
  }

  window.toggleAgree = function () {
    agreed = !agreed;
    $("exchange-checkbox")?.classList.toggle("checked", agreed);
    $("exchange-agree")?.setAttribute("aria-checked", agreed ? "true" : "false");
    formMessage("");
    validate(false);
  };

  window.switchTab = function (mode) {
    if (mode !== "buy" && mode !== "sell") return;
    side = mode;
    $("tab-buy")?.classList.toggle("active", mode === "buy");
    $("tab-sell")?.classList.toggle("active", mode === "sell");

    // Продажа не включается до реализации серверного сценария выдачи одноразового адреса.
    const buyOnly = mode === "buy";
    const sum = document.querySelector("#page-exchange .exchange-sum");
    const walletField = $("exchange-wallet")?.closest(".exchange-field");
    if (sum) sum.hidden = !buyOnly;
    if (walletField) walletField.hidden = !buyOnly;
    if (mode === "sell") {
      formMessage("Оформление продажи пока недоступно. Мы не будем создавать заявку, пока сервер не сможет безопасно выдать адрес для перевода USDT.", false);
    } else {
      formMessage("");
    }
    validate(false);
  };

  window.createApplication = async function () {
    if (submitting || side !== "buy") return;
    const data = validate(true);
    if (!data.valid) {
      formMessage(!agreed ? "Подтвердите согласие с правилами." : "Проверьте заполнение обязательных полей.");
      const firstInvalid = document.querySelector("#page-exchange .exchange-field-input.invalid") ||
        (!data.amountText ? $("exchange-sum") : null);
      firstInvalid?.focus({ preventScroll: false });
      firstInvalid?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    if (!initData) {
      formMessage("Откройте приложение через Telegram-бота, чтобы подтвердить вашу учётную запись.");
      return;
    }

    submitting = true;
    validate(false);
    formMessage("");
    try {
      const order = await request("/orders", {
        method: "POST",
        body: JSON.stringify({
          side: "buy",
          amount: data.amount,
          last_name: data.last_name,
          first_name: data.first_name,
          middle_name: data.middle_name,
          wallet: data.wallet
        })
      });
      $("success-number").textContent = "Заявка №" + order.id;
      $("success-text").textContent = order.message || "Заявка принята и передана оператору.";
      const title = document.querySelector("#page-success .success-title");
      if (title) title.textContent = "ЗАЯВКА ПРИНЯТА";
      window.showPage("page-success");
      ["exchange-sum", ...fields].forEach((id) => {
        const input = $(id);
        if (input) {
          input.value = "";
          syncFloatingField(input);
          setFieldError(id, "");
        }
      });
      agreed = false;
      $("exchange-checkbox")?.classList.remove("checked");
      validate(false);
    } catch (error) {
      formMessage(error.message || "Ошибка отправки заявки. Проверьте соединение и попробуйте ещё раз.");
    } finally {
      submitting = false;
      validate(false);
    }
  };

  async function loadRates() {
    try {
      const rates = await request("/rates");
      if ($("rates-buy")) $("rates-buy").textContent = rates.buy + " RUB";
      if ($("rates-sell")) $("rates-sell").textContent = rates.sell + " RUB";
      const stamp = $("rates-updated");
      if (stamp) stamp.textContent = "Последнее изменение курса: " + new Date(rates.updated_at * 1000).toLocaleString("ru-RU");
    } catch (_) {
      if ($("rates-buy")) $("rates-buy").textContent = "Уточняйте у оператора";
      if ($("rates-sell")) $("rates-sell").textContent = "Уточняйте у оператора";
    }
  }

  async function renderOrders() {
    const page = $("page-orders");
    if (!page) return;
    const title = page.querySelector(".stub-title");
    const output = page.querySelector(".stub-text");
    if (title) title.textContent = "МОИ ЗАЯВКИ";
    if (!output) return;
    output.textContent = "Загружаем…";
    try {
      const orders = await request("/orders");
      output.replaceChildren();
      if (!orders.length) {
        output.textContent = "У вас пока нет заявок.";
        return;
      }
      orders.forEach((order) => {
        const item = document.createElement("div");
        item.style.cssText = "padding:12px 0;border-bottom:1px solid #ffffff30;text-align:left";
        const heading = document.createElement("strong");
        heading.textContent = "№" + order.id + " · " + (order.side === "buy" ? "Покупка" : "Продажа") + " · " + order.amount;
        const details = document.createElement("small");
        details.textContent = order.status + " · " + new Date(order.created_at * 1000).toLocaleString("ru-RU");
        item.append(heading, document.createElement("br"), details);
        output.append(item);
      });
    } catch (error) {
      output.textContent = error.message;
    }
  }

  const originalShowPage = window.showPage;
  window.showPage = function (id) {
    originalShowPage(id);
    if (id === "page-orders") renderOrders();
    if (id === "page-rates") loadRates();
    if (id === "page-exchange") {
      validate(false);
      requestAnimationFrame(() => {
        const active = document.querySelector("#page-exchange .exchange-field-input:focus");
        if (active) active.scrollIntoView({ block: "center" });
      });
    }
  };

  ["exchange-sum", ...fields].forEach((id) => {
    const input = $(id);
    if (!input) return;
    input.addEventListener("input", () => {
      syncFloatingField(input);
      setFieldError(id, "");
      formMessage("");
      validate(false);
    });
    input.addEventListener("focus", () => {
      syncFloatingField(input);
      window.setTimeout(() => {
        if (document.activeElement === input) input.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 220);
    });
    input.addEventListener("blur", () => syncFloatingField(input));
    syncFloatingField(input);
  });

  // Prevent the agreement label's default navigation while preserving its inline toggle.
  $("exchange-agree")?.setAttribute("role", "checkbox");
  $("exchange-agree")?.setAttribute("aria-checked", "false");
  $("exchange-agree")?.setAttribute("tabindex", "0");
  $("exchange-agree")?.addEventListener("keydown", (event) => {
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      window.toggleAgree();
    }
  });

  const sumInput = $("exchange-sum");
  if (sumInput) {
    sumInput.addEventListener("input", () => {
      const clean = sumInput.value.replace(/[^0-9.,]/g, "").replace(/([.,].*)[.,]/g, "$1");
      if (clean !== sumInput.value) sumInput.value = clean;
      validate(false);
    });
  }

  window.setInterval(() => {
    if (document.getElementById("page-rates")?.classList.contains("active")) loadRates();
  }, 60000);

  validate(false);
  loadRates();
})();