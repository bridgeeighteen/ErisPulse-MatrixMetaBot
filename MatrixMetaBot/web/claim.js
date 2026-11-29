(() => {
  "use strict";

  const statusEl = document.getElementById("status");
  const claimBtn = document.getElementById("claim");
  const resultEl = document.getElementById("result");
  const resultTitle = document.getElementById("result-title");
  const copyStatus = document.getElementById("copy-status");
  const tokenInput = document.getElementById("access_token");
  const toggleBtn = document.getElementById("toggle-token");
  const tomlEl = document.getElementById("toml");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let hasSecret = false;

  const setStatus = (text, state = "") => {
    statusEl.textContent = text;
    statusEl.dataset.state = state;
  };

  const announce = (text) => {
    copyStatus.textContent = "";
    window.setTimeout(() => {
      copyStatus.textContent = text;
    }, 30);
  };

  const params = new URLSearchParams(location.hash.slice(1));
  const code = params.get("code") || "";
  try {
    history.replaceState(null, "", location.pathname + location.search);
  } catch (_) {
    // The code is one-time; leaving it in the fragment is not ideal but still safe.
  }

  if (!code) {
    setStatus("领取链接无效：缺少一次性领取码。请重新执行 /metabot issue <项目>。", "error");
    return;
  }

  setStatus("点击下方按钮领取 Token。Token 只会显示一次。");
  claimBtn.disabled = false;

  const setValue = (id, value) => {
    const el = document.getElementById(id);
    if (el) el.value = value ?? "";
  };

  const setText = (id, value) => {
    const el = document.getElementById(id);
    if (el) el.textContent = value ?? "";
  };

  const claimEndpoint = () => {
    const match = location.pathname.match(/^(.*\/)claim\/?$/);
    return (match ? match[1] : "/") + "api/claim";
  };

  const render = (data) => {
    setValue("project", data.project);
    setValue("user_id", data.user_id);
    setValue("homeserver", data.homeserver);
    setValue("device_id", data.device_id);
    setValue("access_token", data.access_token);

    const account = data.project;
    setText(
      "toml",
      `[Matrix_Adapter.accounts.${account}]\n` +
        `homeserver = "${data.homeserver}"\n` +
        `access_token = "${data.access_token}"\n` +
        `user_id = "${data.user_id}"\n` +
        `device_id = "${data.device_id}"\n`
    );

    resultEl.hidden = false;
    claimBtn.hidden = true;
    hasSecret = true;
    setStatus("领取成功。请立即保存 Token。", "ok");
    resultTitle.focus({ preventScroll: true });
    resultEl.scrollIntoView({
      block: "nearest",
      behavior: reduceMotion ? "auto" : "smooth",
    });
  };

  const claim = async () => {
    claimBtn.disabled = true;
    claimBtn.setAttribute("aria-busy", "true");
    claimBtn.textContent = "领取中…";
    setStatus("正在验证领取码…");

    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 20000);

    try {
      const resp = await fetch(claimEndpoint(), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        credentials: "omit",
        referrerPolicy: "no-referrer",
        signal: controller.signal,
        body: JSON.stringify({ code }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || "领取失败，请重试。");
      }
      render(data);
    } catch (err) {
      const message =
        err && err.name === "AbortError"
          ? "请求超时，请检查网络后重试。"
          : err && err.message
            ? err.message
            : "领取失败，请重试。";
      setStatus(`${message} 如链接已失效，请重新执行 /metabot issue <项目>。`, "error");
      claimBtn.disabled = false;
      claimBtn.textContent = "重试领取";
    } finally {
      window.clearTimeout(timeout);
      claimBtn.removeAttribute("aria-busy");
    }
  };

  claimBtn.addEventListener("click", claim);

  const copyText = async (text) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {
      // Fall through to the textarea fallback.
    }
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.className = "clipboard-helper";
      area.setAttribute("readonly", "");
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch (_) {
      return false;
    }
  };

  const copyButton = (button, getText, defaultLabel) => {
    let timer = 0;
    button.addEventListener("click", async () => {
      const text = getText();
      if (!text) return;
      const ok = await copyText(text);
      window.clearTimeout(timer);
      if (ok) {
        button.textContent = "已复制";
        announce(`${defaultLabel}已复制到剪贴板。`);
        timer = window.setTimeout(() => {
          button.textContent = defaultLabel;
        }, 1600);
      } else {
        button.textContent = "请手动复制";
        announce(`无法自动复制${defaultLabel}，请手动选择并复制。`);
        timer = window.setTimeout(() => {
          button.textContent = defaultLabel;
        }, 2400);
      }
    });
  };

  copyButton(document.getElementById("copy-token"), () => tokenInput.value, "复制 Token");
  copyButton(document.getElementById("copy-toml"), () => tomlEl.textContent, "复制配置");

  toggleBtn.addEventListener("click", () => {
    const shown = tokenInput.type === "text";
    tokenInput.type = shown ? "password" : "text";
    toggleBtn.setAttribute("aria-pressed", String(!shown));
    toggleBtn.textContent = shown ? "显示" : "隐藏";
  });

  window.addEventListener("beforeunload", (event) => {
    if (!hasSecret) return;
    event.preventDefault();
    event.returnValue = "";
  });

  window.addEventListener("pagehide", () => {
    tokenInput.value = "";
    tomlEl.textContent = "";
  });
})();
