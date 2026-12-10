let appState = null;
let lastLogSeq = 0;
let selectedIds = new Set();
let accFilter = 'all';
let ctxTargetId = null;
let configHydrated = false;

async function apiCall(path, method = 'GET', body = null) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body !== null) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtNum(n) {
  if (n === null || n === undefined || n === '') return '—';
  return Number(n).toLocaleString('vi-VN');
}

function fmtDelta(n) {
  const v = Number(n || 0);
  if (v > 0) return { txt: `+${v.toLocaleString('vi-VN')}`, cls: 'metric-delta pos mono' };
  if (v < 0) return { txt: v.toLocaleString('vi-VN'), cls: 'metric-delta neg mono' };
  return { txt: '+0', cls: 'metric-delta zero mono' };
}

function switchTab(tabName) {
  document.querySelectorAll('.nav-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tab === tabName);
  });
  document.querySelectorAll('.tab-view').forEach(sec => {
    sec.classList.toggle('active', sec.id === `tab-${tabName}`);
  });
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add('open');
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove('open');
}

function hydrateInputsOnce(cfg) {
  if (!cfg) return;
  document.getElementById('inp-country').value = cfg.country || 'VN';
  document.getElementById('inp-live-target').value = cfg.liveTarget || '';
  document.getElementById('inp-cloud-eyes').value = cfg.cloudEyes || 1;
  document.getElementById('inp-cloud-mins').value = cfg.cloudDurationMinutes || 60;
  document.getElementById('inp-concurrency').value = cfg.concurrency || 5;
  document.getElementById('inp-watch-sec').value = cfg.watchSeconds || 20;
  document.getElementById('sel-mon-interval').value = String(cfg.monitorIntervalSec || 10);

  document.getElementById('cfg-api-key').value = cfg.apiKey || '';
  document.getElementById('cfg-signer-url').value = cfg.signerUrl || 'https://vip-sign.minmintool.site';
  document.getElementById('cfg-proxy-mode').value = cfg.proxyMode || 'per_account';
  document.getElementById('cfg-acc-per-proxy').value = cfg.accountsPerProxy || 3;
  document.getElementById('cfg-proxy-pool').value = (cfg.proxyPool || []).join('\n');
  document.getElementById('cfg-monitor-proxy').value = cfg.monitorProxy || '';

  document.getElementById('flag-simulate-wait').checked = cfg.simulateWait !== false;
  document.getElementById('flag-connect-ws').checked = cfg.connectWs !== false;
  document.getElementById('flag-pull-stream').checked = cfg.pullStream !== false;
  document.getElementById('flag-report-hb').checked = cfg.reportHeartbeat !== false;
  document.getElementById('flag-send-exit').checked = cfg.sendExit !== false;
  document.getElementById('flag-bypass-stream').checked = cfg.bypassStreamProxy !== false;
  document.getElementById('flag-stream-lite').checked = cfg.streamLiteMode !== false;
  document.getElementById('flag-send-like').checked = Boolean(cfg.sendLike);

  syncPresetAndChipsUI(cfg);
}

function getEnabledCookieCount() {
  if (appState?.summary && typeof appState.summary.enabledAccounts === 'number') {
    return appState.summary.enabledAccounts;
  }
  return (appState?.accounts || []).filter(a => a.enabled).length;
}

function syncPresetAndChipsUI(cfg) {
  if (!cfg) return;
  const eng = cfg.engineMode || 'cloud_server';
  document.querySelectorAll('[data-enginemode]').forEach(b => {
    b.classList.toggle('active', b.dataset.enginemode === eng);
  });
  const cloudPanel = document.getElementById('step2-cloud-panel');
  const localPanel = document.getElementById('step2-local-panel');
  const heroDesc = document.getElementById('hero-engine-desc');
  if (cloudPanel && localPanel) {
    cloudPanel.style.display = eng === 'cloud_server' ? 'block' : 'none';
    localPanel.style.display = eng === 'local_sdk' ? 'block' : 'none';
  }

  const enabledCnt = getEnabledCookieCount();
  const autoAll = cfg.cloudEyesAutoAll !== false;
  const rawEyes = Number(cfg.cloudEyes || 1);
  const cEyes = enabledCnt > 0 ? (autoAll ? enabledCnt : Math.max(1, Math.min(enabledCnt, rawEyes))) : 0;
  const cMins = Number(cfg.cloudDurationMinutes || 60);
  const rate = Number(appState?.summary?.cloudSignsPerHour || 7);
  const perEye = Math.max(1, Math.ceil((rate * cMins) / 60.0));
  const totalSigns = cEyes * perEye;

  const inpEyes = document.getElementById('inp-cloud-eyes');
  if (inpEyes) {
    if (enabledCnt <= 0) {
      inpEyes.value = 0;
      inpEyes.disabled = true;
      inpEyes.max = 1;
    } else {
      inpEyes.disabled = false;
      inpEyes.max = enabledCnt;
      if (document.activeElement !== inpEyes) {
        inpEyes.value = cEyes;
      }
    }
  }

  const btnAll = document.getElementById('btn-cloud-eyes-all');
  const isAllActive = enabledCnt <= 0 || autoAll || cEyes >= enabledCnt;
  if (btnAll) {
    btnAll.textContent = enabledCnt > 0 ? `Tất cả (${enabledCnt})` : 'Theo Cookie (0)';
    btnAll.classList.toggle('active', isAllActive);
  }

  const capLbl = document.getElementById('cloud-eyes-cap-lbl');
  if (capLbl) {
    capLbl.textContent = enabledCnt > 0 ? `Tối đa ${enabledCnt} mắt (1:1)` : '1 Cookie = 1 mắt';
  }

  if (heroDesc && eng === 'cloud_server') {
    heroDesc.innerHTML = `<span><strong>Khuyên dùng API Tiết Kiệm:</strong> Server giữ WS liên tục (<span class="mono">HB_REQ 5s, Aegis</span>) &middot; ${rate} lượt/mắt/giờ &middot; <strong>1 Cookie = 1 mắt (không bù Guest)</strong>.</span>`;
  }
  const cloudModeBtn = document.querySelector('[data-enginemode="cloud_server"]');
  if (cloudModeBtn) {
    cloudModeBtn.textContent = `API Tiết Kiệm (${rate}L/h)`;
  }
  document.querySelectorAll('[data-cloudsub]').forEach(el => {
    const m = Number(el.dataset.cloudsub || 60);
    const s = Math.max(1, Math.ceil((rate * m) / 60.0));
    el.textContent = `${s}L`;
  });
  document.querySelectorAll('[data-cloudeyes]').forEach(c => {
    const val = Number(c.dataset.cloudeyes);
    const over = enabledCnt <= 0 || val > enabledCnt;
    c.disabled = over;
    c.classList.toggle('active', !over && !isAllActive && val === cEyes);
  });
  document.querySelectorAll('[data-cloudmins]').forEach(p => {
    p.classList.toggle('active', Number(p.dataset.cloudmins) === cMins);
  });
  const costPill = document.getElementById('cloud-cost-pill');
  if (costPill) {
    costPill.style.display = eng === 'cloud_server' ? 'inline-flex' : 'none';
    costPill.textContent = enabledCnt > 0
      ? `${totalSigns.toLocaleString('vi-VN')} lượt (${cEyes} mắt × ${cMins}p)`
      : '0 lượt (Cần thêm Cookie · 1:1)';
  }

  const th = Number(cfg.concurrency || 5);
  document.querySelectorAll('[data-threads]').forEach(c => {
    c.classList.toggle('active', Number(c.dataset.threads) === th);
  });
  const rm = cfg.runMode === 'continuous_loop' ? 'continuous_loop' : 'single_pass';
  document.querySelectorAll('[data-runmode]').forEach(b => {
    b.classList.toggle('active', b.dataset.runmode === rm);
  });

  const preset = cfg.presetCode || 'safe_20s';
  const selPreset = document.getElementById('sel-local-preset');
  if (selPreset && preset !== 'custom' && preset !== 'guest_fast') {
    selPreset.value = preset;
  }
}

function applyStateSnapshot(snap, incrementalLogs = false) {
  appState = snap;
  if (!configHydrated) {
    hydrateInputsOnce(snap.config);
    configHydrated = true;
  } else {
    syncPresetAndChipsUI(snap.config);
  }

  document.getElementById('hdr-sdk-ver').textContent = `SDK ${snap.sdkVersion || 'v2.4.1'}`;
  document.getElementById('nav-acc-count').textContent = snap.summary.totalAccounts;

  // Header Key badge
  const hasKey = Boolean((snap.config.apiKey || '').trim());
  const keyDot = document.getElementById('hdr-key-dot');
  const keyLbl = document.getElementById('hdr-key-label');
  if (!hasKey) {
    keyDot.className = 'dot-indicator warn';
    keyLbl.textContent = 'Chưa nhập Key';
  } else if (snap.keyInfo) {
    keyDot.className = 'dot-indicator ok';
    const bal = snap.keyInfo.balanceVnd ?? snap.keyInfo.remainingQuota ?? snap.keyInfo.remaining;
    keyLbl.textContent = bal !== undefined ? `Key OK · ${fmtNum(bal)}` : 'Key Hợp Lệ';
  } else {
    keyDot.className = 'dot-indicator ok';
    const k = snap.config.apiKey;
    keyLbl.textContent = `${k.slice(0, 9)}...`;
  }

  // Run / Pause / Stop buttons
  const runBtn = document.getElementById('btn-run-toggle');
  const runLbl = runBtn.querySelector('.btn-label');
  const stopBtn = document.getElementById('btn-run-stop');
  if (!snap.summary.isRunning) {
    runBtn.className = 'btn btn-primary';
    runLbl.textContent = 'Chạy';
    stopBtn.disabled = true;
  } else if (snap.summary.isPaused) {
    runBtn.className = 'btn btn-primary is-paused';
    runLbl.textContent = 'Tiếp tục';
    stopBtn.disabled = false;
  } else {
    runBtn.className = 'btn btn-primary is-running';
    runLbl.textContent = `Tạm dừng (${snap.summary.activeHolders})`;
    stopBtn.disabled = false;
  }

  // Proxy badge
  const pMode = snap.config.proxyMode || 'per_account';
  const nPer = snap.config.accountsPerProxy || 3;
  const pModeMap = {
    per_account: '1:1 Proxy',
    group_n: `${nPer} Acc/Proxy`,
    shared_pool: `Kho xoay (${(snap.config.proxyPool || []).length})`,
    direct: 'Trực tiếp'
  };
  document.getElementById('st-proxy-mode-label').textContent = pModeMap[pMode] || pMode;
  const pBadge = document.getElementById('proxy-banner-badge');
  if (pBadge) {
    pBadge.style.color = pMode === 'direct' ? 'var(--ms-amber)' : 'var(--ms-emerald)';
    pBadge.textContent = pMode === 'direct' ? 'Trực tiếp' : (snap.config.bypassStreamProxy ? 'Split-Tunnel' : 'Full Proxy');
  }

  // Summary counts
  document.getElementById('st-total-acc').textContent = snap.summary.totalAccounts;
  document.getElementById('st-ready-acc').textContent = snap.summary.readyAccounts;
  document.getElementById('st-alive-acc').textContent = snap.summary.aliveVerified;
  document.getElementById('st-weak-acc').textContent = snap.summary.weakOrDeadAccounts;

  // Monitor toggle & metrics
  const monOn = Boolean(snap.liveMonitor.isMonitoring);
  document.getElementById('seg-mon-on').classList.toggle('active', monOn);
  document.getElementById('seg-mon-off').classList.toggle('active', !monOn);

  renderLiveMetrics(snap);
  renderAccountTables();
  renderLogs(snap.logs || [], !incrementalLogs);

  if (snap.lastLogSeq) lastLogSeq = snap.lastLogSeq;

  const stLeft = document.getElementById('status-left');
  if (snap.summary.isRunning) {
    stLeft.textContent = `Đang thực thi phiên Live · ${snap.summary.activeHolders} kết nối WS đang giữ · Thành công: ${snap.summary.successRuns}`;
  } else if (monOn) {
    stLeft.textContent = `Đang tự động theo dõi chỉ số phòng Live mỗi ${snap.config.monitorIntervalSec}s`;
  } else {
    stLeft.textContent = 'Sẵn sàng thực thi · Mọi yêu cầu ký thông qua X-API-Key trên vip-sign.minmintool.site';
  }
}

function renderLiveMetrics(snap) {
  const latest = snap.liveMonitor?.latest;
  const strip = document.getElementById('room-info-strip');

  document.getElementById('m-ws-ccu').textContent = fmtNum(Math.max(snap.summary.highestWsCcu || 0, latest?.maxWsCcu || 0));
  document.getElementById('m-active-holders').textContent = `${snap.summary.activeHolders || 0} giữ`;

  const okRuns = snap.summary.successRuns || 0;
  const fbRuns = snap.summary.fallbackUid0Runs || 0;
  const realUidRuns = Math.max(0, okRuns - fbRuns);
  document.getElementById('m-run-ok').textContent = fmtNum(okRuns);
  document.getElementById('m-run-uid-real').textContent = fmtNum(realUidRuns);
  document.getElementById('m-run-uid0').textContent = fmtNum(fbRuns);
  document.getElementById('m-run-fail').textContent = fmtNum(snap.summary.failedRuns || 0);

  if (!latest) {
    strip.style.display = 'none';
    return;
  }

  strip.style.display = 'flex';
  const badge = document.getElementById('room-status-badge');
  if (latest.isTerminate) {
    badge.className = 'badge badge-danger';
    badge.textContent = 'TẮT';
  } else {
    badge.className = 'badge badge-emerald';
    badge.textContent = 'LIVE';
  }
  document.getElementById('room-nickname').textContent = latest.nickname || 'Shopee Live';
  document.getElementById('room-sid').textContent = latest.sessionId || '—';
  document.getElementById('room-title').textContent = latest.title || '(Không có tiêu đề)';
  document.getElementById('room-updated-at').textContent = latest.time || '—';

  const baseObj = snap.liveMonitor.baseline || {};
  document.getElementById('m-viewer-cnt').textContent = fmtNum(latest.viewerCount);
  const elBaseCnt = document.getElementById('m-base-cnt');
  if (elBaseCnt) elBaseCnt.textContent = fmtNum(baseObj.viewerCount ?? latest.viewerCount);
  const elBaseTime = document.getElementById('m-base-time');
  if (elBaseTime) elBaseTime.textContent = baseObj.time || 'mốc gốc';
  document.getElementById('m-like-cnt').textContent = fmtNum(latest.likeCnt);

  const dv = fmtDelta(latest.deltaViewer);
  const dl = fmtDelta(latest.deltaLike);

  const elDv = document.getElementById('m-viewer-delta');
  elDv.textContent = dv.txt; elDv.className = dv.cls;
  const elDl = document.getElementById('m-like-delta');
  elDl.textContent = dl.txt; elDl.className = dl.cls;

  renderSparkline(snap.liveMonitor.history || []);
}

function renderSparkline(history) {
  document.getElementById('chart-points-lbl').textContent = `${history.length} mốc`;
  const ccuLine = document.getElementById('spark-ccu-line');
  const memLine = document.getElementById('spark-member-line');
  if (!history.length) {
    ccuLine.setAttribute('points', '');
    memLine.setAttribute('points', '');
    return;
  }

  const w = 360;
  const h = 50;
  const padY = 5;
  const ccuVals = history.map(p => Math.max(Number(p.viewerCount || 0), Number(p.maxWsCcu || 0)));
  const holdVals = history.map(p => Number(p.activeSdkHolders || 0));

  const buildPts = (vals) => {
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const span = Math.max(1, maxV - minV);
    return vals.map((v, idx) => {
      const x = vals.length === 1 ? w / 2 : (idx / (vals.length - 1)) * w;
      const y = padY + (1 - (v - minV) / span) * (h - padY * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');
  };

  ccuLine.setAttribute('points', buildPts(ccuVals));
  memLine.setAttribute('points', buildPts(holdVals));
}

function scoreBadgeHtml(acc) {
  const sc = Number(acc.effectiveScore ?? acc.structureScore ?? 0);
  const cls = (acc.readyForLiveUid && acc.healthState !== 'dead' && sc >= 75)
    ? 'score-pill score-high mono'
    : (acc.readyForLiveUid && acc.healthState !== 'dead' ? 'score-pill score-mid mono' : 'score-pill score-low mono');
  return `<span class="${cls}" title="${esc(acc.fieldNote)}">${sc}/100</span>`;
}

function fieldsTagsHtml(acc) {
  const okTags = (acc.presentFields || []).slice(0, 3).map(f => `<span class="field-tag ok mono">${esc(f)}</span>`).join('');
  const criticalMiss = (acc.missingFields || []).filter(f => f === 'SPC_ST' || f === 'SPC_U' || f === 'SPC_F').slice(0, 2);
  const missTags = criticalMiss.map(f => `<span class="field-tag miss mono">-${esc(f)}</span>`).join('');
  const shortSrc = String(acc.sourceType || '').replace('Web (Thiếu SPC_ST)', 'Web').replace('Web+ST (Android)', 'Web+ST').replace('Web (Đủ SPC_ST)', 'Web+ST');
  return `<span style="white-space:nowrap;"><span style="font-weight:700;font-size:10.5px;color:var(--ms-text-sec);margin-right:4px;">${esc(shortSrc)}</span>${okTags}${missTags}</span>`;
}

function runStatusBadgeHtml(acc) {
  const st = acc.runState || 'idle';
  if (st === 'running') return `<span class="badge badge-accent">${esc(acc.runSummary)}</span>`;
  if (st === 'ok') return `<span class="badge badge-emerald">${esc(acc.runSummary)}</span>`;
  if (st === 'fallback_guest') return `<span class="badge badge-amber">${esc(acc.runSummary)}</span>`;
  if (st === 'failed') return `<span class="badge badge-danger">${esc(acc.runSummary)}</span>`;
  return `<span style="color:var(--ms-muted);font-size:11.5px;">${esc(acc.runSummary || 'Chờ chạy')}</span>`;
}

function healthBadgeHtml(acc) {
  const hs = acc.healthState || 'unchecked';
  if (hs === 'alive') return `<span class="badge badge-emerald">${esc(acc.healthMessage)}</span>`;
  if (hs === 'dead') return `<span class="badge badge-danger">${esc(acc.healthMessage)}</span>`;
  if (hs === 'checking') return `<span class="badge badge-accent">Đang kiểm tra...</span>`;
  if (hs === 'error') return `<span class="badge badge-amber" title="${esc(acc.healthMessage)}">Lỗi kiểm tra</span>`;
  return `<span class="badge badge-neutral">Chưa check SDK</span>`;
}

function maskProxy(px, maxLen = 26) {
  if (!px) return '<span style="color:var(--ms-faint);">Kho / Trực tiếp</span>';
  const s = String(px);
  if (s.length <= maxLen) return `<span class="mono">${esc(s)}</span>`;
  return `<span class="mono" title="${esc(s)}">${esc(s.slice(0, maxLen - 2))}..</span>`;
}

function renderAccountTables() {
  if (!appState) return;
  const all = appState.accounts || [];
  const q = (document.getElementById('inp-acc-search')?.value || '').trim().toLowerCase();

  // Mini table (Tab 1)
  const miniBody = document.getElementById('mini-acc-tbody');
  if (!all.length) {
    miniBody.innerHTML = `<tr><td colspan="7" style="text-align:center;padding:28px;color:var(--ms-muted);">Chưa có tài khoản Cookie nào. Bấm <strong>+ Thêm</strong> để nạp danh sách Cookie &amp; Proxy (1 Cookie = 1 mắt xem thật, không bù Guest).</td></tr>`;
  } else {
    miniBody.innerHTML = all.map((acc, i) => {
      const checked = selectedIds.has(acc.id) ? 'checked' : '';
      const nameStr = acc.username || acc.label || (acc.uid ? `UID ${acc.uid}` : `Acc #${i + 1}`);
      return `<tr oncontextmenu="openCtxMenu(event, '${acc.id}')">
        <td><input type="checkbox" ${checked} onchange="toggleSelectOne('${acc.id}', this.checked)"></td>
        <td class="mono" style="color:var(--ms-muted);">${i + 1}</td>
        <td style="white-space:nowrap;">
          <span style="font-weight:700;">${esc(nameStr)}</span>
          <span class="mono" style="font-size:10px;color:var(--ms-muted);margin-left:4px;">${acc.uid ? '#' + esc(acc.uid) : ''}</span>
        </td>
        <td>${fieldsTagsHtml(acc)}</td>
        <td>${scoreBadgeHtml(acc)}</td>
        <td>${maskProxy(acc.proxy, 19)}</td>
        <td style="white-space:nowrap;">${runStatusBadgeHtml(acc)}</td>
      </tr>`;
    }).join('');
  }

  // Full table (Tab 2)
  const filtered = all.filter(acc => {
    if (accFilter === 'ready' && !(acc.readyForLiveUid && acc.healthState !== 'dead')) return false;
    if (accFilter === 'weak' && acc.readyForLiveUid) return false;
    if (accFilter === 'dead' && acc.healthState !== 'dead') return false;
    if (q) {
      const hay = `${acc.label} ${acc.username} ${acc.uid} ${acc.proxy} ${acc.sourceType} ${acc.scoreGrade}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const fullBody = document.getElementById('full-acc-tbody');
  if (!filtered.length) {
    fullBody.innerHTML = `<tr><td colspan="10" style="text-align:center;padding:34px;color:var(--ms-muted);">Không có tài khoản nào khớp bộ lọc hiện tại.</td></tr>`;
  } else {
    fullBody.innerHTML = filtered.map((acc, i) => {
      const checked = selectedIds.has(acc.id) ? 'checked' : '';
      const enChecked = acc.enabled ? 'checked' : '';
      const nameStr = acc.username || acc.label || (acc.uid ? `UID ${acc.uid}` : `Acc #${i + 1}`);
      return `<tr oncontextmenu="openCtxMenu(event, '${acc.id}')">
        <td><input type="checkbox" ${checked} onchange="toggleSelectOne('${acc.id}', this.checked)"></td>
        <td class="mono">${i + 1}</td>
        <td><input type="checkbox" ${enChecked} onchange="toggleEnableAccount('${acc.id}', this.checked)"></td>
        <td style="white-space:nowrap;">
          <span style="font-weight:700;">${esc(nameStr)}</span>
          <span class="mono" style="font-size:10px;color:var(--ms-muted);margin-left:4px;">#${esc(acc.uid || '—')}</span>
        </td>
        <td>${fieldsTagsHtml(acc)}</td>
        <td style="white-space:nowrap;">
          ${scoreBadgeHtml(acc)}
          <span style="font-size:10px;color:var(--ms-muted);margin-left:3px;">${esc(acc.scoreGrade)}</span>
        </td>
        <td>${healthBadgeHtml(acc)}</td>
        <td>${maskProxy(acc.proxy)}</td>
        <td>${runStatusBadgeHtml(acc)}</td>
        <td>
          <button type="button" class="btn btn-xs" onclick="openEditAccountModal('${acc.id}')">Sửa</button>
        </td>
      </tr>`;
    }).join('');
  }
}

function renderLogs(logs, replaceAll = false) {
  const box = document.getElementById('console-logs');
  if (replaceAll) box.innerHTML = '';
  if (!logs.length) return;

  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const frag = document.createDocumentFragment();
  logs.forEach(item => {
    const div = document.createElement('div');
    div.className = 'log-line';
    const cls = item.level === 'ok' ? 'log-ok'
              : (item.level === 'warn' ? 'log-warn'
              : (item.level === 'error' ? 'log-error' : 'log-info'));
    div.innerHTML = `<span class="log-ts">[${esc(item.time)}]</span><span class="${cls}">${esc(item.message)}</span>`;
    frag.appendChild(div);
  });
  box.appendChild(frag);
  while (box.childNodes.length > 350) {
    box.removeChild(box.firstChild);
  }
  if (nearBottom || replaceAll) {
    box.scrollTop = box.scrollHeight;
  }
}

/* ================= USER ACTIONS ================= */
async function saveQuickConfig(extra = {}) {
  const enabledCnt = getEnabledCookieCount();
  const rawEyes = Number(document.getElementById('inp-cloud-eyes').value || 1);
  const clampedEyes = enabledCnt > 0 ? Math.max(1, Math.min(enabledCnt, rawEyes)) : 1;
  const payload = {
    country: document.getElementById('inp-country').value,
    liveTarget: document.getElementById('inp-live-target').value.trim(),
    cloudEyes: clampedEyes,
    cloudDurationMinutes: Number(document.getElementById('inp-cloud-mins').value || 60),
    concurrency: Number(document.getElementById('inp-concurrency').value || 5),
    watchSeconds: Number(document.getElementById('inp-watch-sec').value || 20),
    ...extra
  };
  const res = await apiCall('/api/config', 'POST', payload);
  syncPresetAndChipsUI(res.data.config);
  applyStateSnapshot(res.data, false);
}

function setEngineMode(mode) {
  saveQuickConfig({ engineMode: mode });
}

function pickAllCookieEyes() {
  const enabledCnt = getEnabledCookieCount();
  const inp = document.getElementById('inp-cloud-eyes');
  if (inp && enabledCnt > 0) inp.value = enabledCnt;
  saveQuickConfig({ cloudEyes: Math.max(1, enabledCnt), cloudEyesAutoAll: true });
}

function pickCloudEyes(n) {
  const enabledCnt = getEnabledCookieCount();
  if (enabledCnt <= 0) return;
  const clamped = Math.max(1, Math.min(enabledCnt, Number(n || 1)));
  document.getElementById('inp-cloud-eyes').value = clamped;
  saveQuickConfig({ cloudEyes: clamped, cloudEyesAutoAll: clamped >= enabledCnt });
}

function onManualCloudEyesChange() {
  const enabledCnt = getEnabledCookieCount();
  const inp = document.getElementById('inp-cloud-eyes');
  if (enabledCnt <= 0) {
    if (inp) inp.value = 0;
    return;
  }
  const clamped = Math.max(1, Math.min(enabledCnt, Number(inp.value || 1)));
  if (inp) inp.value = clamped;
  saveQuickConfig({ cloudEyes: clamped, cloudEyesAutoAll: clamped >= enabledCnt });
}

function pickCloudDuration(mins) {
  document.getElementById('inp-cloud-mins').value = mins;
  saveQuickConfig({ cloudDurationMinutes: mins });
}

function pickThreads(n) {
  document.getElementById('inp-concurrency').value = n;
  saveQuickConfig({ concurrency: n });
}

function setRunMode(mode) {
  saveQuickConfig({ runMode: mode === 'continuous_loop' ? 'continuous_loop' : 'single_pass' });
}

function applyPreset(code) {
  const presets = {
    safe_20s: { presetCode: 'safe_20s', watchSeconds: 20, simulateWait: true, sendExit: true, sendLike: false, bypassStreamProxy: true, runMode: 'single_pass' },
    steady_35s: { presetCode: 'steady_35s', watchSeconds: 35, simulateWait: true, sendExit: true, sendLike: false, bypassStreamProxy: true, runMode: 'single_pass' },
    hold_no_exit: { presetCode: 'hold_no_exit', watchSeconds: 60, simulateWait: true, sendExit: false, sendLike: false, bypassStreamProxy: true, runMode: 'single_pass' },
    loop_ccu: { presetCode: 'loop_ccu', watchSeconds: 30, simulateWait: true, sendExit: false, sendLike: false, bypassStreamProxy: true, runMode: 'continuous_loop' },
    with_likes: { presetCode: 'with_likes', watchSeconds: 25, simulateWait: true, sendExit: true, sendLike: true, bypassStreamProxy: true, runMode: 'single_pass' }
  };
  const p = presets[code] || presets.safe_20s;
  document.getElementById('inp-watch-sec').value = p.watchSeconds;
  document.getElementById('flag-simulate-wait').checked = p.simulateWait;
  document.getElementById('flag-send-exit').checked = p.sendExit;
  document.getElementById('flag-send-like').checked = p.sendLike;
  document.getElementById('flag-bypass-stream').checked = p.bypassStreamProxy;
  saveQuickConfig(p);
}

async function inspectLiveNow(resetBaseline = false) {
  const btn = document.getElementById('btn-inspect-live');
  btn.disabled = true;
  try {
    const target = document.getElementById('inp-live-target').value.trim();
    const country = document.getElementById('inp-country').value;
    const res = await apiCall('/api/live/inspect', 'POST', { liveTarget: target, country, resetBaseline });
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  } finally {
    btn.disabled = false;
  }
}

async function toggleMonitor(enable) {
  try {
    const target = document.getElementById('inp-live-target').value.trim();
    const intervalSec = Number(document.getElementById('sel-mon-interval').value || 10);
    const res = await apiCall('/api/live/monitor', 'POST', { enable, liveTarget: target, intervalSec });
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  }
}

async function changeMonitorInterval(val) {
  const sec = Number(val || 10);
  await saveQuickConfig({ monitorIntervalSec: sec });
}

async function onToggleRun() {
  try {
    const enabledCnt = getEnabledCookieCount();
    if (!appState?.summary?.isRunning && enabledCnt <= 0) {
      alert('Chưa có Cookie nào đang bật. Vui lòng bấm "+ Thêm" để nạp Cookie trước (bao nhiêu Cookie chạy tối đa bấy nhiêu mắt, không bù Guest).');
      return;
    }
    const rawEyes = Number(document.getElementById('inp-cloud-eyes').value || enabledCnt || 1);
    const clampedEyes = enabledCnt > 0 ? Math.max(1, Math.min(enabledCnt, rawEyes)) : 1;
    const payload = {
      country: document.getElementById('inp-country').value,
      liveTarget: document.getElementById('inp-live-target').value.trim(),
      cloudEyes: clampedEyes,
      cloudDurationMinutes: Number(document.getElementById('inp-cloud-mins').value || 60),
      concurrency: Number(document.getElementById('inp-concurrency').value || 5),
      watchSeconds: Number(document.getElementById('inp-watch-sec').value || 20)
    };
    const res = await apiCall('/api/run/toggle', 'POST', payload);
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  }
}

async function onStopRun() {
  const res = await apiCall('/api/run/stop', 'POST', {});
  applyStateSnapshot(res.data, false);
}

function toggleKeyMask() {
  const inp = document.getElementById('cfg-api-key');
  inp.type = inp.type === 'password' ? 'text' : 'password';
}

async function verifyApiKeyNow() {
  const box = document.getElementById('key-check-result');
  box.textContent = 'Đang kết nối máy chủ MinSign kiểm tra X-API-Key...';
  try {
    const apiKey = document.getElementById('cfg-api-key').value.trim();
    const signerUrl = document.getElementById('cfg-signer-url').value.trim();
    const res = await apiCall('/api/key/check', 'POST', { apiKey, signerUrl });
    box.innerHTML = `<strong style="color:var(--ms-emerald);">Xác thực thành công:</strong> <span class="mono">${esc(JSON.stringify(res.keyInfo))}</span>`;
    applyStateSnapshot(res.data, false);
  } catch (err) {
    box.innerHTML = `<strong style="color:var(--ms-danger);">Lỗi xác thực Key:</strong> ${esc(err.message)}`;
  }
}

async function saveFlagsConfig() {
  const res = await apiCall('/api/config', 'POST', {
    simulateWait: document.getElementById('flag-simulate-wait').checked,
    connectWs: document.getElementById('flag-connect-ws').checked,
    pullStream: document.getElementById('flag-pull-stream').checked,
    reportHeartbeat: document.getElementById('flag-report-hb').checked,
    sendExit: document.getElementById('flag-send-exit').checked,
    bypassStreamProxy: document.getElementById('flag-bypass-stream').checked,
    streamLiteMode: document.getElementById('flag-stream-lite').checked,
    sendLike: document.getElementById('flag-send-like').checked,
    presetCode: 'custom'
  });
  syncPresetAndChipsUI(res.data.config);
  applyStateSnapshot(res.data, false);
}

async function saveProxyPoolSettings(notify = false) {
  const res = await apiCall('/api/config', 'POST', {
    proxyMode: document.getElementById('cfg-proxy-mode').value,
    accountsPerProxy: Number(document.getElementById('cfg-acc-per-proxy').value || 3),
    proxyPoolText: document.getElementById('cfg-proxy-pool').value,
    monitorProxy: document.getElementById('cfg-monitor-proxy').value.trim()
  });
  applyStateSnapshot(res.data, false);
  if (notify) alert('Đã lưu cấu hình Kho Proxy.');
}

async function applyPoolToAllAccounts() {
  const res = await apiCall('/api/accounts/assign-proxy', 'POST', {
    ids: [],
    proxyMode: document.getElementById('cfg-proxy-mode').value,
    accountsPerProxy: Number(document.getElementById('cfg-acc-per-proxy').value || 3),
    proxiesText: document.getElementById('cfg-proxy-pool').value
  });
  applyStateSnapshot(res.data, false);
}

/* ================= ACCOUNT MANAGEMENT & MODALS ================= */
function openImportModal() {
  if (appState?.config) {
    document.getElementById('imp-proxy-mode').value = appState.config.proxyMode || 'per_account';
    document.getElementById('imp-acc-per-proxy').value = appState.config.accountsPerProxy || 3;
  }
  toggleImpNBox();
  openModal('modal-import');
}

function toggleImpNBox() {
  const mode = document.getElementById('imp-proxy-mode').value;
  document.getElementById('imp-n-wrap').style.opacity = mode === 'group_n' ? '1' : '0.45';
}

async function submitImportAccounts() {
  const accountsText = document.getElementById('imp-cookies-text').value;
  if (!accountsText.trim()) {
    alert('Vui lòng dán ít nhất 1 dòng Cookie.');
    return;
  }
  try {
    const res = await apiCall('/api/accounts/import', 'POST', {
      accountsText,
      proxiesText: document.getElementById('imp-proxies-text').value,
      proxyMode: document.getElementById('imp-proxy-mode').value,
      accountsPerProxy: Number(document.getElementById('imp-acc-per-proxy').value || 3),
      replaceExisting: document.getElementById('imp-replace').checked
    });
    document.getElementById('imp-cookies-text').value = '';
    closeModal('modal-import');
    hydrateInputsOnce(res.data.config);
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  }
}

function openAssignProxyModal() {
  const selCnt = selectedIds.size;
  document.getElementById('assign-target-hint').textContent = selCnt > 0
    ? `Đang chọn ${selCnt} tài khoản để gán Proxy (bỏ chọn nếu muốn áp dụng toàn bộ).`
    : 'Áp dụng phân bổ Proxy cho toàn bộ tài khoản trong danh sách.';
  if (appState?.config) {
    document.getElementById('asg-proxy-mode').value = appState.config.proxyMode === 'group_n' ? 'group_n' : 'per_account';
    document.getElementById('asg-acc-per-proxy').value = appState.config.accountsPerProxy || 3;
    document.getElementById('asg-proxies-text').value = (appState.config.proxyPool || []).join('\n');
  }
  openModal('modal-proxy');
}

async function submitAssignProxies() {
  try {
    const res = await apiCall('/api/accounts/assign-proxy', 'POST', {
      ids: Array.from(selectedIds),
      proxyMode: document.getElementById('asg-proxy-mode').value,
      accountsPerProxy: Number(document.getElementById('asg-acc-per-proxy').value || 3),
      proxiesText: document.getElementById('asg-proxies-text').value
    });
    closeModal('modal-proxy');
    hydrateInputsOnce(res.data.config);
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  }
}

function openEditAccountModal(id) {
  const acc = (appState?.accounts || []).find(a => a.id === id);
  if (!acc) return;
  document.getElementById('edit-acc-id').value = acc.id;
  document.getElementById('edit-acc-label').value = acc.label || '';
  document.getElementById('edit-acc-proxy').value = acc.proxy || '';
  document.getElementById('edit-acc-cookie').value = acc.rawCookie || '';
  document.getElementById('edit-acc-diagnosis').innerHTML =
    `<strong>Điểm đánh giá: ${acc.effectiveScore}/100 (${esc(acc.scoreGrade)})</strong><br>` +
    `<span style="color:var(--ms-text-sec);">${esc(acc.fieldNote)}</span>`;
  openModal('modal-edit-acc');
}

async function submitEditAccount() {
  const id = document.getElementById('edit-acc-id').value;
  const res = await apiCall('/api/accounts/update', 'POST', {
    id,
    label: document.getElementById('edit-acc-label').value,
    proxy: document.getElementById('edit-acc-proxy').value,
    rawCookie: document.getElementById('edit-acc-cookie').value
  });
  closeModal('modal-edit-acc');
  applyStateSnapshot(res.data, false);
}

async function toggleEnableAccount(id, enabled) {
  const res = await apiCall('/api/accounts/update', 'POST', { id, enabled });
  applyStateSnapshot(res.data, false);
}

function toggleSelectOne(id, checked) {
  if (checked) selectedIds.add(id);
  else selectedIds.delete(id);
}

function toggleSelectAll(checked) {
  selectedIds.clear();
  if (checked && appState?.accounts) {
    appState.accounts.forEach(a => selectedIds.add(a.id));
  }
  renderAccountTables();
}

function setAccFilter(f) {
  accFilter = f;
  document.querySelectorAll('[data-accfilter]').forEach(b => {
    b.classList.toggle('active', b.dataset.accfilter === f);
  });
  renderAccountTables();
}

async function checkAllAccountsHealth() {
  try {
    const res = await apiCall('/api/accounts/check-health', 'POST', { ids: [] });
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  }
}

async function checkSelectedOrAllHealth() {
  try {
    const res = await apiCall('/api/accounts/check-health', 'POST', { ids: Array.from(selectedIds) });
    applyStateSnapshot(res.data, false);
  } catch (err) {
    alert(err.message);
  }
}

async function deleteSelectedAccounts() {
  if (!selectedIds.size) {
    alert('Chưa tích chọn tài khoản nào.');
    return;
  }
  const res = await apiCall('/api/accounts/delete', 'POST', { ids: Array.from(selectedIds), filterMode: 'selected' });
  selectedIds.clear();
  applyStateSnapshot(res.data, false);
}

async function deleteInvalidAccounts() {
  const res = await apiCall('/api/accounts/delete', 'POST', { ids: [], filterMode: 'invalid' });
  applyStateSnapshot(res.data, false);
}

/* ================= RIGHT-CLICK CONTEXT MENU ================= */
function openCtxMenu(e, id) {
  e.preventDefault();
  ctxTargetId = id;
  const menu = document.getElementById('ctx-menu');
  menu.style.display = 'block';
  const x = Math.min(e.clientX, window.innerWidth - 240);
  const y = Math.min(e.clientY, window.innerHeight - 160);
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
}

document.addEventListener('click', () => {
  const menu = document.getElementById('ctx-menu');
  if (menu) menu.style.display = 'none';
});

async function ctxAction(act) {
  if (!ctxTargetId) return;
  const id = ctxTargetId;
  if (act === 'check') {
    try {
      const res = await apiCall('/api/accounts/check-health', 'POST', { ids: [id] });
      applyStateSnapshot(res.data, false);
    } catch (err) { alert(err.message); }
  } else if (act === 'edit') {
    openEditAccountModal(id);
  } else if (act === 'toggle') {
    const acc = (appState?.accounts || []).find(a => a.id === id);
    if (acc) await toggleEnableAccount(id, !acc.enabled);
  } else if (act === 'delete') {
    const res = await apiCall('/api/accounts/delete', 'POST', { ids: [id], filterMode: 'selected' });
    selectedIds.delete(id);
    applyStateSnapshot(res.data, false);
  }
}

async function clearLogs() {
  const res = await apiCall('/api/logs/clear', 'POST', {});
  lastLogSeq = res.data.lastLogSeq || 0;
  document.getElementById('console-logs').innerHTML = '';
}

function copyLogs() {
  const txt = document.getElementById('console-logs').innerText || '';
  navigator.clipboard.writeText(txt);
}

/* ================= POLLING LOOP ================= */
async function pollStateLoop() {
  try {
    const res = await apiCall(`/api/state?since=${lastLogSeq}`);
    applyStateSnapshot(res.data, lastLogSeq > 0);
  } catch (_) {}
  setTimeout(pollStateLoop, 1200);
}

window.addEventListener('DOMContentLoaded', async () => {
  try {
    const res = await apiCall('/api/state?since=0');
    applyStateSnapshot(res.data, false);
  } catch (_) {}
  setTimeout(pollStateLoop, 1200);
});
