(() => {
  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  if (tg) {
    tg.ready();
    tg.expand();
  }

  let allRegions = [];
  let toastTimer = null;
  let autoSyncedOnce = false;

  const $ = (id) => document.getElementById(id);

  function haptic(type = "light") {
    try {
      if (tg && tg.HapticFeedback) {
        if (type === "success" || type === "warning" || type === "error") {
          tg.HapticFeedback.notificationOccurred(type);
        } else {
          tg.HapticFeedback.impactOccurred(type);
        }
      }
    } catch (_) {}
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3000);
  }

  function confirmDialog(message) {
    return new Promise((resolve) => {
      if (tg && typeof tg.showConfirm === "function") {
        tg.showConfirm(message, (ok) => resolve(Boolean(ok)));
      } else {
        resolve(window.confirm(message));
      }
    });
  }

  function formatHourLabel(hour) {
    const period = hour < 12 ? "am" : "pm";
    const h12 = hour % 12 === 0 ? 12 : hour % 12;
    return `${h12}:00 ${period}`;
  }

  function populateHourSelect(selectEl, selectedHour = 7) {
    selectEl.innerHTML = "";
    for (let h = 0; h < 24; h++) {
      const opt = document.createElement("option");
      opt.value = String(h);
      opt.textContent = formatHourLabel(h);
      if (h === selectedHour) opt.selected = true;
      selectEl.appendChild(opt);
    }
  }

  async function apiFetch(path, options = {}) {
    const headers = {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    };
    if (tg && tg.initData) {
      headers["X-Telegram-Init-Data"] = tg.initData;
    }

    const res = await fetch(path, { ...options, headers });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Error ${res.status}`);
    }
    return data;
  }

  function getBrowserFallbackTimezone() {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
    } catch (_) {
      return null;
    }
  }

  function populateTimezoneSelect(selectedIana) {
    const select = $("tz-select");
    select.innerHTML = "";

    let foundSelected = false;
    for (const region of allRegions) {
      const group = document.createElement("optgroup");
      group.label = region.label;
      for (const opt of region.options) {
        const optionEl = document.createElement("option");
        optionEl.value = opt.iana;
        optionEl.textContent = `${opt.label} (${opt.utc_offset})`;
        if (opt.iana === selectedIana) {
          optionEl.selected = true;
          foundSelected = true;
        }
        group.appendChild(optionEl);
      }
      select.appendChild(group);
    }

    if (selectedIana && !foundSelected) {
      const custom = document.createElement("option");
      custom.value = selectedIana;
      custom.textContent = selectedIana;
      custom.selected = true;
      select.insertBefore(custom, select.firstChild);
    }
  }

  function renderState(state) {
    $("loading").classList.add("hidden");
    $("content").classList.remove("hidden");

    $("greeting").textContent = `Hola, ${state.user.first_name}`;

    // Compact automatic timezone status
    const tz = state.timezone;
    const ipTz = tz.detected_from_ip && tz.detected_from_ip.time_zone;
    const activeTz = tz.time_zone || ipTz || getBrowserFallbackTimezone();

    if (tz.timezone_skipped) {
      $("tz-current-label").textContent = "Horario por defecto (10:00 pm Pacífico)";
      $("tz-source-note").textContent = "Pulse «Cambiar» para usar su zona horaria local";
    } else if (activeTz) {
      const offsetStr = tz.utc_offset || (tz.detected_from_ip && tz.detected_from_ip.utc_offset) || "";
      $("tz-current-label").textContent = offsetStr ? `${activeTz} (${offsetStr})` : activeTz;
      $("tz-source-note").textContent =
        ipTz && activeTz === ipTz
          ? "Detectada automáticamente por IP (cambio de horario incluido)"
          : "Ajuste automático de cambio de horario (DST) incluido";
    } else {
      $("tz-current-label").textContent = "Zona horaria automática";
      $("tz-source-note").textContent = "Se detectará automáticamente al suscribirse";
    }

    populateTimezoneSelect(activeTz);

    // Active subscriptions list
    const subsList = $("subs-list");
    subsList.innerHTML = "";
    $("subs-count").textContent = String(state.subscriptions.length);

    if (state.subscriptions.length === 0) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "Todavía no tiene suscripciones activas. Añada una del catálogo de abajo.";
      subsList.appendChild(empty);
    } else {
      for (const sub of state.subscriptions) {
        const card = document.createElement("div");
        card.className = "sub-item";

        const titleEl = document.createElement("div");
        titleEl.className = "sub-title";
        titleEl.textContent = sub.title;

        const metaEl = document.createElement("div");
        metaEl.className = "sub-meta";
        const scheduleText = tz.timezone_skipped
          ? "10:00 pm Pacífico (día anterior)"
          : `Cada día a las ${sub.preferred_time_label}`;
        metaEl.textContent = `${scheduleText} • Próximo envío: ${sub.next_send_local_label}`;

        const actions = document.createElement("div");
        actions.className = "sub-actions";

        if (!tz.timezone_skipped) {
          const hourSel = document.createElement("select");
          hourSel.className = "select";
          populateHourSelect(hourSel, sub.preferred_hour);
          hourSel.addEventListener("change", async () => {
            try {
              const updated = await apiFetch(`/api/v1/subscriptions/${sub.id}`, {
                method: "PATCH",
                body: JSON.stringify({ preferred_hour: Number(hourSel.value) }),
              });
              haptic("success");
              renderState(updated);
              showToast("Hora de entrega actualizada");
            } catch (err) {
              haptic("error");
              showToast(err.message);
            }
          });
          actions.appendChild(hourSel);
        }

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-danger btn-sm";
        delBtn.textContent = "Eliminar";
        delBtn.addEventListener("click", async () => {
          const ok = await confirmDialog(`¿Eliminar la suscripción "${sub.title}"?`);
          if (!ok) return;
          try {
            const updated = await apiFetch(`/api/v1/subscriptions/${sub.id}`, {
              method: "DELETE",
            });
            haptic("warning");
            renderState(updated);
            showToast("Suscripción eliminada");
          } catch (err) {
            haptic("error");
            showToast(err.message);
          }
        });
        actions.appendChild(delBtn);

        card.appendChild(titleEl);
        card.appendChild(metaEl);
        card.appendChild(actions);
        subsList.appendChild(card);
      }
    }

    // Material catalog
    const catalogList = $("catalog-list");
    catalogList.innerHTML = "";
    for (const item of state.catalog) {
      const row = document.createElement("div");
      row.className = "catalog-item";

      if (item.image_url) {
        const img = document.createElement("img");
        img.className = "catalog-thumb";
        img.src = item.image_url;
        img.alt = item.content_name;
        row.appendChild(img);
      } else {
        const ph = document.createElement("div");
        ph.className = "catalog-placeholder";
        ph.textContent = "📖";
        row.appendChild(ph);
      }

      const body = document.createElement("div");
      body.className = "catalog-body";
      const t = document.createElement("div");
      t.className = "catalog-title";
      t.textContent = item.content_name;
      const k = document.createElement("div");
      k.className = "catalog-kind";
      k.textContent = item.title;
      body.appendChild(t);
      body.appendChild(k);
      row.appendChild(body);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = item.subscribed ? "btn btn-secondary btn-sm" : "btn btn-primary btn-sm";
      btn.textContent = item.subscribed ? "Suscrito ✓" : "Añadir";
      btn.disabled = item.subscribed;
      btn.addEventListener("click", async () => {
        try {
          const chosenHour = Number($("new-sub-hour").value || 7);
          const updated = await apiFetch("/api/v1/subscriptions", {
            method: "POST",
            body: JSON.stringify({
              material_slug: item.slug,
              preferred_hour: chosenHour,
            }),
          });
          haptic("success");
          renderState(updated);
          showToast(`Suscrito a ${item.content_name}`);
        } catch (err) {
          haptic("error");
          showToast(err.message);
        }
      });
      row.appendChild(btn);
      catalogList.appendChild(row);
    }

    $("danger-section").classList.toggle("hidden", !state.user.registered);
  }

  async function saveTimezone(timeZone, silent = false) {
    try {
      const updated = await apiFetch("/api/v1/timezone", {
        method: "PUT",
        body: JSON.stringify({ time_zone: timeZone, skipped: false }),
      });
      renderState(updated);
      if (!silent) {
        haptic("success");
        $("tz-override-panel").classList.add("hidden");
        showToast(`Zona horaria: ${timeZone}`);
      }
    } catch (err) {
      if (!silent) {
        haptic("error");
        showToast(err.message);
      }
    }
  }

  function wireEvents() {
    $("btn-toggle-tz-edit").addEventListener("click", () => {
      $("tz-override-panel").classList.toggle("hidden");
    });

    $("btn-close-tz-edit").addEventListener("click", () => {
      $("tz-override-panel").classList.add("hidden");
    });

    $("tz-select").addEventListener("change", () => {
      const val = $("tz-select").value;
      if (val) saveTimezone(val, false);
    });

    $("btn-reset-ip-tz").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/v1/timezone/detect");
        const tz = res.time_zone || getBrowserFallbackTimezone();
        if (tz) {
          await saveTimezone(tz, false);
        } else {
          showToast("No se pudo detectar automáticamente; elija una zona de la lista.");
        }
      } catch (err) {
        haptic("error");
        showToast(err.message);
      }
    });

    $("btn-unsub-all").addEventListener("click", async () => {
      const ok = await confirmDialog(
        "¿Está seguro/a de que desea eliminar TODAS sus suscripciones y datos?"
      );
      if (!ok) return;
      try {
        const updated = await apiFetch("/api/v1/subscriber", { method: "DELETE" });
        haptic("warning");
        renderState(updated);
        showToast("Todas sus suscripciones fueron eliminadas");
      } catch (err) {
        haptic("error");
        showToast(err.message);
      }
    });
  }

  async function init() {
    populateHourSelect($("new-sub-hour"), 7);
    wireEvents();
    try {
      const [tzData, settingsData] = await Promise.all([
        apiFetch("/api/v1/timezones"),
        apiFetch("/api/v1/settings"),
      ]);
      allRegions = tzData.regions || [];

      // Default to automatic IP-based timezone seamlessly on first open
      const tz = settingsData.timezone;
      if (!autoSyncedOnce && !tz.time_zone && !tz.timezone_skipped) {
        autoSyncedOnce = true;
        const autoTz =
          (tz.detected_from_ip && tz.detected_from_ip.time_zone) || getBrowserFallbackTimezone();
        if (autoTz) {
          await saveTimezone(autoTz, true);
          return;
        }
      }

      renderState(settingsData);
    } catch (err) {
      $("loading").innerHTML = `<p class="muted">⚠️ No se pudo cargar: ${err.message}</p>`;
    }
  }

  init();
})();
