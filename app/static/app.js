(() => {
  const toastEl = document.getElementById("live-toast");

  function showToast(message, kind = "info") {
    if (!toastEl) return;
    toastEl.className = `flash flash-${kind}`;
    toastEl.textContent = message;
    toastEl.classList.remove("hidden");
  }

  // Show/Hide password toggles
  document.querySelectorAll("[data-toggle-pw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-toggle-pw");
      const input = targetId ? document.getElementById(targetId) : null;
      if (!input) return;
      const isHidden = input.type === "password";
      input.type = isHidden ? "text" : "password";
      btn.textContent = isHidden ? "Hide" : "Show";
    });
  });

  function applyPublicUrl(publicUrl) {
    if (!publicUrl) return;
    const box = document.getElementById("public-url-box");
    const pending = document.getElementById("quick-tunnel-pending");
    const mainLink = document.getElementById("global-admin-link");
    const copyBtn = document.getElementById("copy-public-url-btn");
    const linkAdmin = document.getElementById("global-link-admin");
    const linkSite1 = document.getElementById("global-link-site1");
    const linkSite2 = document.getElementById("global-link-site2");
    const linkSite3 = document.getElementById("global-link-site3");
    const metricWrap = document.getElementById("metric-public-url-wrap");

    if (box) box.classList.remove("hidden");
    if (pending) pending.classList.add("hidden");
    if (mainLink) {
      mainLink.href = `${publicUrl}/admin`;
      mainLink.textContent = publicUrl;
    }
    if (copyBtn) copyBtn.setAttribute("data-copy", publicUrl);
    if (linkAdmin) linkAdmin.href = `${publicUrl}/admin`;
    if (linkSite1) linkSite1.href = `${publicUrl}/site1/`;
    if (linkSite2) linkSite2.href = `${publicUrl}/site2/`;
    if (linkSite3) linkSite3.href = `${publicUrl}/site3/`;
    if (metricWrap) {
      metricWrap.innerHTML = "";
      const a = document.createElement("a");
      a.href = `${publicUrl}/admin`;
      a.target = "_blank";
      a.id = "public-url-link";
      a.textContent = publicUrl;
      metricWrap.appendChild(a);
    }
  }

  // Speak IP Now
  const speakForm = document.getElementById("speak-ip-form");
  const speakResult = document.getElementById("speak-result");

  if (speakForm && speakResult) {
    speakForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const formData = new FormData(speakForm);
      const csrfToken = formData.get("csrf_token");
      const btn = document.getElementById("speak-ip-btn");
      if (btn) btn.disabled = true;

      try {
        const res = await fetch(speakForm.action, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "X-CSRF-Token": String(csrfToken || ""),
          },
          body: formData,
        });
        const data = await res.json();
        speakResult.classList.remove("hidden");
        if (res.ok && data.ok) {
          speakResult.className = "flash flash-success";
          speakResult.textContent = `IP announcement triggered: ${data.announcement}`;
        } else {
          speakResult.className = "flash flash-error";
          speakResult.textContent = data.error || "Failed to trigger IP announcement.";
        }
      } catch (_err) {
        speakResult.className = "flash flash-error";
        speakResult.textContent = "Network error while triggering IP announcement.";
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }

  // Refresh Status (supports silent auto-poll)
  const refreshBtn = document.getElementById("refresh-status-btn");
  async function refreshStatus(silent = false) {
    if (refreshBtn && !silent) refreshBtn.disabled = true;
    try {
      const res = await fetch("/admin/api/status", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!res.ok) return null;
      const data = await res.json();
      const net = data.network;
      if (!net) return null;

      const cpu = document.getElementById("cpu-metric");
      const cpuBar = document.getElementById("cpu-bar");
      const ram = document.getElementById("ram-metric");
      const ramBar = document.getElementById("ram-bar");
      const ramSub = document.getElementById("ram-sub");
      const disk = document.getElementById("disk-metric");
      const diskBar = document.getElementById("disk-bar");
      const diskSub = document.getElementById("disk-sub");
      const tunnelBadge = document.getElementById("tunnel-badge");
      const tunnelMode = document.getElementById("tunnel-mode-label");
      const ttsPreview = document.getElementById("tts-preview-text");

      if (cpu) cpu.textContent = `${net.system.cpu_percent}%`;
      if (cpuBar) cpuBar.style.width = `${Math.min(100, net.system.cpu_percent)}%`;
      if (ram) ram.textContent = `${net.system.mem_percent}%`;
      if (ramBar) ramBar.style.width = `${Math.min(100, net.system.mem_percent)}%`;
      if (ramSub) ramSub.textContent = `${net.system.mem_used_mb} / ${net.system.mem_total_mb} MB`;
      if (disk) disk.textContent = `${net.system.disk_free_gb} GB`;
      if (diskBar) diskBar.style.width = `${Math.min(100, net.system.disk_used_pct)}%`;
      if (diskSub) diskSub.textContent = `of ${net.system.disk_total_gb} GB total`;
      if (tunnelBadge) {
        tunnelBadge.textContent = net.tunnel.status;
        tunnelBadge.className = `status-pill ${net.tunnel.connected ? "status-ok" : "status-warn"}`;
      }
      if (tunnelMode) {
        if (net.tunnel.connected && net.tunnel.mode === "quick") {
          tunnelMode.textContent = "Free Quick Tunnel Active";
        } else if (net.tunnel.connected && net.tunnel.mode === "named") {
          tunnelMode.textContent = "Cloudflare Named Tunnel";
        } else if (net.tunnel.mode === "quick") {
          tunnelMode.textContent = "Connecting Quick Tunnel...";
        } else {
          tunnelMode.textContent = "Local LAN Only (Tunnel Off)";
        }
      }
      if (ttsPreview) ttsPreview.textContent = net.tts_announcement;
      if (net.tunnel.public_url) {
        applyPublicUrl(net.tunnel.public_url);
      }
      if (!silent) {
        showToast("Status refreshed.", "success");
      }
      return net;
    } finally {
      if (refreshBtn && !silent) refreshBtn.disabled = false;
    }
  }

  if (refreshBtn) {
    refreshBtn.addEventListener("click", () => refreshStatus(false));
  }

  // Auto-poll Quick Tunnel URL immediately when tunnel is starting so no manual refresh or re-login is needed
  const dashRoot = document.getElementById("dashboard-root");
  if (dashRoot) {
    const mode = dashRoot.getAttribute("data-tunnel-mode");
    const hasUrl = dashRoot.getAttribute("data-has-public-url") === "1";
    if (mode === "quick" && !hasUrl) {
      let attempts = 0;
      const pollTimer = setInterval(async () => {
        attempts += 1;
        const net = await refreshStatus(true);
        if ((net && net.tunnel && net.tunnel.public_url) || attempts >= 20) {
          clearInterval(pollTimer);
          if (net && net.tunnel && net.tunnel.public_url) {
            showToast(`Global link ready: ${net.tunnel.public_url}`, "success");
          }
        }
      }, 2000);
    }
  }

  // Restart / Refresh Server
  const restartForm = document.getElementById("restart-server-form");
  if (restartForm) {
    restartForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!window.confirm("Reload Nginx, Flask Admin workers, and Cloudflare Tunnel now?")) {
        return;
      }
      const btn = document.getElementById("restart-server-btn");
      const formData = new FormData(restartForm);
      const csrfToken = formData.get("csrf_token");
      if (btn) btn.disabled = true;
      showToast("Restarting server services...", "info");

      try {
        const res = await fetch(restartForm.action, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "X-CSRF-Token": String(csrfToken || ""),
          },
          body: formData,
        });
        const data = await res.json();
        if (res.ok && data.ok) {
          showToast(`${data.message} Reconnecting...`, "success");
          setTimeout(async () => {
            for (let i = 0; i < 12; i++) {
              try {
                const probe = await fetch("/healthz", { cache: "no-store" });
                if (probe.ok) {
                  window.location.reload();
                  return;
                }
              } catch (_e) {}
              await new Promise((r) => setTimeout(r, 500));
            }
            window.location.reload();
          }, 900);
        } else {
          showToast(data.error || "Server restart failed.", "error");
          if (btn) btn.disabled = false;
        }
      } catch (_err) {
        showToast("Waiting for server to come back online...", "info");
        setTimeout(() => window.location.reload(), 1800);
      }
    });
  }

  // Copy Buttons
  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const value = btn.getAttribute("data-copy") || "";
      if (!value) return;
      try {
        await navigator.clipboard.writeText(value);
        showToast(`Copied: ${value}`, "success");
      } catch (_err) {
        showToast(`Copy manually: ${value}`, "info");
      }
    });
  });

  // Code Editor Tab + Ctrl+S
  const editor = document.getElementById("code-editor");
  const editorForm = document.getElementById("editor-form");
  if (editor) {
    editor.addEventListener("keydown", (event) => {
      if (event.key === "Tab") {
        event.preventDefault();
        const start = editor.selectionStart;
        const end = editor.selectionEnd;
        editor.value = editor.value.substring(0, start) + "  " + editor.value.substring(end);
        editor.selectionStart = editor.selectionEnd = start + 2;
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        if (editorForm) editorForm.submit();
      }
    });
  }
})();
