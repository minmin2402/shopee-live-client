"""
MinShopee Live Session Client & Account Inspector — Desktop GUI powered by MinSign Native SDK (minsign_sdk.dll).
Requires a valid X-API-Key from https://vip-sign.minmintool.site.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import random
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, request, send_from_directory

from cookie_inspector import evaluate_cookie

RUNTIME_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", RUNTIME_DIR))

for candidate_sdk_dir in (RUNTIME_DIR / "sdk", BUNDLE_DIR / "sdk", RUNTIME_DIR):
    if candidate_sdk_dir.exists() and str(candidate_sdk_dir) not in sys.path:
        sys.path.insert(0, str(candidate_sdk_dir))

from minsign_sdk import MinSignClient, MinSignError  # noqa: E402

DATA_DIR = Path(os.environ.get("MINSIGN_LIVE_DATA_DIR") or (RUNTIME_DIR / "live_client_data"))
CONFIG_PATH = DATA_DIR / "config.json"
ACCOUNTS_PATH = DATA_DIR / "accounts.json"
VAULT_PATH = DATA_DIR / "devices_vault.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "apiKey": "",
    "signerUrl": "https://vip-sign.minmintool.site",
    "engineMode": "cloud_server",   # cloud_server ("API Tiết Kiệm" 7 signs/eye/hour) | local_sdk (minsign_sdk.dll)
    "cloudEyes": 1,
    "cloudEyesAutoAll": True,       # Tự đồng bộ Số mắt = Số Cookie đang bật (1 Cookie = 1 mắt, không bù Guest)
    "cloudDurationMinutes": 60,
    "allowGuestFill": False,
    "country": "VN",
    "liveTarget": "",
    "concurrency": 5,
    "watchSeconds": 60,
    "presetCode": "safe_20s",
    "simulateWait": True,
    "connectWs": True,
    "pullStream": True,
    "reportHeartbeat": True,
    "sendExit": True,
    "sendLike": False,
    "likeCount": 2,
    "bypassStreamProxy": True,
    "streamLiteMode": True,
    "runMode": "single_pass",       # single_pass | continuous_loop (1 Cookie = 1 mắt, bỏ guest_batch)
    "proxyMode": "per_account",     # per_account | group_n | shared_pool | direct
    "accountsPerProxy": 3,
    "monitorIntervalSec": 10,
    "monitorProxy": "",
    "proxyPool": [],
}


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


def resolve_ui_dir() -> Path:
    for cand in (RUNTIME_DIR / "ui", BUNDLE_DIR / "ui"):
        if (cand / "index.html").is_file():
            return cand
    return RUNTIME_DIR / "ui"


def resolve_dll_path() -> Path:
    candidates = [
        RUNTIME_DIR / "sdk" / "minsign_sdk.dll",
        RUNTIME_DIR / "minsign_sdk.dll",
        RUNTIME_DIR / "bin" / "win-x64" / "minsign_sdk.dll",
        BUNDLE_DIR / "sdk" / "minsign_sdk.dll",
        BUNDLE_DIR / "minsign_sdk.dll",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    raise FileNotFoundError("Không tìm thấy minsign_sdk.dll trong thư mục sdk/ hoặc cạnh file thực thi.")


def read_sdk_version_static() -> str:
    try:
        dll_path = resolve_dll_path()
        lib = ctypes.CDLL(str(dll_path))
        lib.MinSign_Version.argtypes = []
        lib.MinSign_Version.restype = ctypes.c_void_p
        lib.MinSign_Free.argtypes = [ctypes.c_void_p]
        lib.MinSign_Free.restype = None
        ptr = lib.MinSign_Version()
        if not ptr:
            return "v2.4.0"
        try:
            raw = ctypes.cast(ptr, ctypes.c_char_p).value or b"{}"
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            ver = str((parsed.get("data") or {}).get("version") or parsed.get("version") or "2.4.0")
            return ver if ver.startswith("v") else f"v{ver}"
        finally:
            lib.MinSign_Free(ptr)
    except Exception:
        return "v2.4.0"


def split_clean_lines(text: str) -> List[str]:
    if not text:
        return []
    out: List[str] = []
    for raw in str(text).splitlines():
        s = raw.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def expand_proxy_template(proxy_str: str, session_tag: str, country: str) -> str:
    s = (proxy_str or "").strip()
    if not s:
        return ""
    s = s.replace("{country}", (country or "vn").lower()).replace("{COUNTRY}", (country or "VN").upper())
    if "{session}" in s:
        s = s.replace("{session}", session_tag)
    return s


class LiveClientAppState:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sdk_lock = threading.Lock()
        self._client: Optional[MinSignClient] = None
        self._client_sig: str = ""

        self.sdk_version: str = read_sdk_version_static()
        self.config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self.accounts: List[Dict[str, Any]] = []
        self.key_info: Optional[Dict[str, Any]] = None

        self.logs: List[Dict[str, Any]] = []
        self._log_seq: int = 0

        # Live target realtime monitoring
        self.is_monitoring: bool = False
        self._monitor_stop = threading.Event()
        self.baseline_metric: Optional[Dict[str, Any]] = None
        self.latest_metric: Optional[Dict[str, Any]] = None
        self.live_history: List[Dict[str, Any]] = []

        # Live session execution runner
        self.is_running: bool = False
        self.is_paused: bool = False
        self._run_stop = threading.Event()
        self.active_holders: int = 0
        self.session_success: int = 0
        self.session_fallback_uid0: int = 0
        self.session_failed: int = 0
        self.highest_ws_ccu: int = 0
        self.active_cloud_job_id: str = ""
        self.cloud_signs_per_hour: int = 7

        self._load_persisted()
        self.add_log("ok", f"Đã kết nối nhân MinSign Native SDK ({self.sdk_version}).")

    def _load_persisted(self) -> None:
        try:
            if CONFIG_PATH.is_file():
                saved_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(saved_cfg, dict):
                    self.config.update(saved_cfg)
            if ACCOUNTS_PATH.is_file():
                saved_accs = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))
                if isinstance(saved_accs, list):
                    hydrated: List[Dict[str, Any]] = []
                    for item in saved_accs:
                        if isinstance(item, dict) and item.get("rawCookie"):
                            acc = self._hydrate_account_dict(item)
                            acc["runState"] = "idle"
                            acc["runSummary"] = "Chờ chạy"
                            hydrated.append(acc)
                    self.accounts = hydrated
            self.config["allowGuestFill"] = False
            if self.config.get("runMode") == "guest_batch":
                self.config["runMode"] = "single_pass"
            if self.config.get("presetCode") == "guest_fast":
                self.config["presetCode"] = "safe_20s"
            self._sync_cloud_eyes_locked()
        except Exception as exc:
            self.add_log("warn", f"Bỏ qua dữ liệu cấu hình cũ không hợp lệ: {exc}")

    def _sync_cloud_eyes_locked(self, force_all: bool = False) -> None:
        enabled_cnt = sum(1 for a in self.accounts if a.get("enabled", True))
        if force_all:
            self.config["cloudEyesAutoAll"] = True
        auto_all = bool(self.config.get("cloudEyesAutoAll", True))
        cur_eyes = int(self.config.get("cloudEyes") or 1)
        if enabled_cnt <= 0:
            self.config["cloudEyes"] = 1
        elif auto_all or cur_eyes > enabled_cnt or cur_eyes <= 0:
            self.config["cloudEyes"] = enabled_cnt
            self.config["cloudEyesAutoAll"] = True

    def _save_config_locked(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save_accounts_locked(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        ACCOUNTS_PATH.write_text(json.dumps(self.accounts, ensure_ascii=False, indent=2), encoding="utf-8")

    def _hydrate_account_dict(self, base: Dict[str, Any]) -> Dict[str, Any]:
        raw = str(base.get("rawCookie") or "").strip()
        health_state = str(base.get("healthState") or "unchecked")
        ev = evaluate_cookie(raw, health_state=health_state)
        acc = {
            "id": str(base.get("id") or uuid.uuid4().hex[:10]),
            "enabled": bool(base.get("enabled", True)),
            "label": str(base.get("label") or ""),
            "rawCookie": raw,
            "normalizedCookie": ev["normalizedCookie"],
            "proxy": str(base.get("proxy") or "").strip(),
            "uid": str(ev["uid"] or base.get("uid") or ""),
            "username": str(base.get("username") or ev["username"] or ""),
            "shopId": str(base.get("shopId") or ev["shopId"] or ""),
            "spcF": ev["spcF"],
            "sourceType": ev["sourceType"],
            "structureScore": ev["structureScore"],
            "effectiveScore": ev["effectiveScore"],
            "scoreGrade": ev["scoreGrade"],
            "readyForLiveUid": ev["readyForLiveUid"],
            "autoPatchedUid": ev["autoPatchedUid"],
            "presentFields": ev["presentFields"],
            "missingFields": ev["missingFields"],
            "fieldNote": ev["fieldNote"],
            "healthState": health_state,
            "healthMessage": str(base.get("healthMessage") or "Chưa kiểm tra Live"),
            "lastCheckedAt": str(base.get("lastCheckedAt") or ""),
            "runState": str(base.get("runState") or "idle"),
            "runSummary": str(base.get("runSummary") or "Chờ chạy"),
            "lastWsCcu": int(base.get("lastWsCcu") or 0),
            "lastWsHeartbeats": int(base.get("lastWsHeartbeats") or 0),
            "lastWsFallback": str(base.get("lastWsFallback") or ""),
            "totalSuccessRuns": int(base.get("totalSuccessRuns") or 0),
            "totalFallbackRuns": int(base.get("totalFallbackRuns") or 0),
            "totalFailedRuns": int(base.get("totalFailedRuns") or 0),
        }
        return acc

    def add_log(self, level: str, message: str) -> None:
        with self._lock:
            self._log_seq += 1
            self.logs.append(
                {
                    "seq": self._log_seq,
                    "time": now_hms(),
                    "level": level,
                    "message": message,
                }
            )
            if len(self.logs) > 400:
                self.logs = self.logs[-400:]

    def clear_logs(self) -> None:
        with self._lock:
            self.logs.clear()

    def get_sdk_client(self) -> MinSignClient:
        with self._lock:
            api_key = str(self.config.get("apiKey") or "").strip()
            signer_url = str(self.config.get("signerUrl") or "https://vip-sign.minmintool.site").strip().rstrip("/")
            country = str(self.config.get("country") or "VN").strip().upper()

        if not api_key:
            raise ValueError("Chưa nhập X-API-Key. Vui lòng điền mã X-API-Key tại góc trên hoặc mục Cấu hình SDK.")

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        dll_path = resolve_dll_path()
        sig = f"{api_key}|{signer_url}|{country}|{dll_path}"

        with self._sdk_lock:
            if self._client is None or self._client_sig != sig:
                self._client = MinSignClient(
                    api_key=api_key,
                    dll_path=str(dll_path),
                    signer_url=signer_url,
                    vault_file_path=str(VAULT_PATH),
                    default_country=country,
                    timeout_ms=30000,
                )
                self._client_sig = sig
            return self._client

    def get_state_snapshot(self, since_seq: int = 0) -> Dict[str, Any]:
        with self._lock:
            ready_cnt = sum(1 for a in self.accounts if a["readyForLiveUid"] and a["healthState"] != "dead")
            weak_cnt = len(self.accounts) - ready_cnt
            logs_out = [l for l in self.logs if l["seq"] > since_seq] if since_seq > 0 else self.logs[-150:]
            try:
                dll_str = str(resolve_dll_path())
            except Exception as exc:
                dll_str = str(exc)

            return {
                "sdkVersion": self.sdk_version,
                "dllPath": dll_str,
                "config": dict(self.config),
                "keyInfo": self.key_info,
                "accounts": list(self.accounts),
                "summary": {
                    "totalAccounts": len(self.accounts),
                    "enabledAccounts": sum(1 for a in self.accounts if a["enabled"]),
                    "readyAccounts": ready_cnt,
                    "weakOrDeadAccounts": weak_cnt,
                    "aliveVerified": sum(1 for a in self.accounts if a["healthState"] == "alive"),
                    "isRunning": self.is_running,
                    "isPaused": self.is_paused,
                    "isMonitoring": self.is_monitoring,
                    "activeHolders": self.active_holders,
                    "successRuns": self.session_success,
                    "fallbackUid0Runs": self.session_fallback_uid0,
                    "failedRuns": self.session_failed,
                    "highestWsCcu": self.highest_ws_ccu,
                    "activeCloudJobId": self.active_cloud_job_id,
                    "cloudSignsPerHour": self.cloud_signs_per_hour,
                },
                "liveMonitor": {
                    "isMonitoring": self.is_monitoring,
                    "baseline": self.baseline_metric,
                    "latest": self.latest_metric,
                    "history": self.live_history[-80:],
                },
                "logs": logs_out,
                "lastLogSeq": self._log_seq,
            }

    def update_config(self, patch: Dict[str, Any]) -> None:
        if not isinstance(patch, dict):
            return
        with self._lock:
            str_keys = ("apiKey", "signerUrl", "engineMode", "country", "liveTarget", "presetCode", "runMode", "proxyMode", "monitorProxy")
            for k in str_keys:
                if k in patch and patch[k] is not None:
                    val = str(patch[k]).strip()
                    if k == "country":
                        val = val.upper() or "VN"
                    elif k == "signerUrl":
                        val = (val or "https://vip-sign.minmintool.site").rstrip("/")
                    self.config[k] = val

            int_bounds = {
                "cloudEyes": (1, 500),
                "cloudDurationMinutes": (15, 720),
                "concurrency": (1, 100),
                "watchSeconds": (5, 3600),
                "likeCount": (1, 20),
                "accountsPerProxy": (1, 500),
                "monitorIntervalSec": (3, 120),
            }
            for k, (lo, hi) in int_bounds.items():
                if k in patch and patch[k] is not None:
                    try:
                        self.config[k] = max(lo, min(hi, int(patch[k])))
                    except Exception:
                        pass

            bool_keys = (
                "cloudEyesAutoAll",
                "simulateWait",
                "connectWs",
                "pullStream",
                "reportHeartbeat",
                "sendExit",
                "sendLike",
                "bypassStreamProxy",
                "streamLiteMode",
            )
            for k in bool_keys:
                if k in patch and patch[k] is not None:
                    self.config[k] = bool(patch[k])

            self.config["allowGuestFill"] = False
            if self.config.get("runMode") == "guest_batch":
                self.config["runMode"] = "single_pass"

            enabled_cnt = sum(1 for a in self.accounts if a.get("enabled", True))
            if patch.get("cloudEyesAutoAll") is True:
                self._sync_cloud_eyes_locked(force_all=True)
            elif "cloudEyes" in patch and patch["cloudEyes"] is not None and enabled_cnt > 0:
                clamped = max(1, min(enabled_cnt, int(self.config.get("cloudEyes") or enabled_cnt)))
                self.config["cloudEyes"] = clamped
                self.config["cloudEyesAutoAll"] = (clamped >= enabled_cnt)
            else:
                self._sync_cloud_eyes_locked()

            if "proxyPoolText" in patch and patch["proxyPoolText"] is not None:
                self.config["proxyPool"] = split_clean_lines(str(patch["proxyPoolText"]))
            elif "proxyPool" in patch and isinstance(patch["proxyPool"], list):
                self.config["proxyPool"] = [str(x).strip() for x in patch["proxyPool"] if str(x).strip()]

            self._save_config_locked()

    def check_api_key(self) -> Dict[str, Any]:
        cli = self.get_sdk_client()
        res = cli.check_api_key()
        try:
            eco_cfg = cli.get_eco_live_buff_status(config_only=True)
            if isinstance(eco_cfg, dict) and eco_cfg.get("signsPerViewerHour"):
                with self._lock:
                    self.cloud_signs_per_hour = int(eco_cfg["signsPerViewerHour"])
        except Exception:
            pass
        with self._lock:
            self.key_info = res if isinstance(res, dict) else {"raw": res}
        self.add_log("ok", "Xác thực X-API-Key với máy chủ MinSign thành công.")
        return self.key_info

    def import_accounts(
        self,
        accounts_text: str,
        proxies_text: str,
        proxy_mode: str,
        accounts_per_proxy: int,
        replace_existing: bool,
    ) -> int:
        trimmed = (accounts_text or "").strip()
        if not trimmed:
            return 0

        raw_entries: List[str] = [trimmed] if trimmed.startswith("[") else split_clean_lines(trimmed)
        proxy_lines = split_clean_lines(proxies_text)
        n_per = max(1, min(500, int(accounts_per_proxy or 3)))
        imported: List[Dict[str, Any]] = []

        def _looks_like_cookie_seg(seg: str) -> bool:
            s = (seg or "").strip()
            if not s:
                return False
            if s.startswith("[") or s.startswith("{"):
                return True
            low = s.lower()
            return any(
                tok in low
                for tok in ("spc_st=", "spc_f=", "spc_u=", "shopee_token=", "csrftoken=", "userid=")
            ) or (";" in s and "=" in s)

        def _looks_like_proxy_seg(seg: str) -> bool:
            s = (seg or "").strip()
            if not s or ";" in s or _looks_like_cookie_seg(s):
                return False
            low = s.lower()
            if low.startswith(("http://", "https://", "socks5://", "socks4://")):
                return True
            cparts = s.split(":")
            if 2 <= len(cparts) <= 4 and "=" not in s:
                return cparts[1].isdigit() and 2 <= len(cparts[1]) <= 5
            return False

        for line in raw_entries:
            label = ""
            cookie_part = line
            inline_proxy = ""

            if not line.startswith("[") and not line.startswith("{") and "|" in line:
                parts = [p.strip() for p in line.split("|")]
                ck_idx = next((i for i, p in enumerate(parts) if _looks_like_cookie_seg(p)), -1)
                px_idx = next(
                    (i for i in range(len(parts) - 1, -1, -1) if i != ck_idx and _looks_like_proxy_seg(parts[i])),
                    -1,
                )
                if ck_idx >= 0:
                    cookie_part = parts[ck_idx]
                    if px_idx >= 0:
                        inline_proxy = parts[px_idx]
                    for i, p in enumerate(parts):
                        if i not in (ck_idx, px_idx) and p:
                            label = p
                            break
                elif len(parts) == 2 and _looks_like_proxy_seg(parts[1]):
                    cookie_part, inline_proxy = parts[0], parts[1]
                elif len(parts) >= 2:
                    label, cookie_part = parts[0], parts[-1]

            if not cookie_part:
                continue

            acc = self._hydrate_account_dict(
                {
                    "label": label,
                    "rawCookie": cookie_part,
                    "proxy": inline_proxy,
                }
            )

            if not acc["proxy"] and proxy_lines and proxy_mode != "direct":
                if proxy_mode == "group_n":
                    p_idx = (len(imported) // n_per) % len(proxy_lines)
                else:
                    p_idx = len(imported) % len(proxy_lines)
                acc["proxy"] = proxy_lines[p_idx]

            imported.append(acc)

        with self._lock:
            if proxy_lines:
                existing_pool = list(self.config.get("proxyPool") or [])
                for px in proxy_lines:
                    if px not in existing_pool:
                        existing_pool.append(px)
                self.config["proxyPool"] = existing_pool
            self.config["proxyMode"] = proxy_mode
            self.config["accountsPerProxy"] = n_per

            if replace_existing:
                self.accounts = imported
            else:
                by_uid = {a["uid"]: i for i, a in enumerate(self.accounts) if a.get("uid")}
                for item in imported:
                    uid = item.get("uid")
                    if uid and uid in by_uid:
                        idx = by_uid[uid]
                        item["id"] = self.accounts[idx]["id"]
                        if not item["proxy"]:
                            item["proxy"] = self.accounts[idx].get("proxy", "")
                        self.accounts[idx] = item
                    else:
                        self.accounts.append(item)

            self._sync_cloud_eyes_locked(force_all=True)
            self._save_config_locked()
            self._save_accounts_locked()

        ready_cnt = sum(1 for a in imported if a["readyForLiveUid"])
        self.add_log(
            "ok",
            f"Đã nạp {len(imported)} tài khoản ({ready_cnt} Acc đủ trường giữ UID thật • Chế độ Proxy: {proxy_mode}).",
        )
        return len(imported)

    def assign_proxies(
        self,
        ids: Optional[List[str]],
        proxies_list: List[str],
        mode: str,
        accounts_per_proxy: int,
    ) -> int:
        n_per = max(1, min(500, int(accounts_per_proxy or 3)))
        updated = 0
        with self._lock:
            if proxies_list:
                self.config["proxyPool"] = proxies_list
            self.config["proxyMode"] = mode
            self.config["accountsPerProxy"] = n_per

            pool = proxies_list if proxies_list else list(self.config.get("proxyPool") or [])
            id_set = set(ids or [])
            targets = [a for a in self.accounts if (not id_set or a["id"] in id_set)]

            for i, acc in enumerate(targets):
                if mode == "direct" or not pool:
                    acc["proxy"] = ""
                elif mode == "group_n":
                    acc["proxy"] = pool[(i // n_per) % len(pool)]
                else:
                    acc["proxy"] = pool[i % len(pool)]
                updated += 1

            self._save_config_locked()
            self._save_accounts_locked()

        self.add_log("info", f"Đã phân bổ Proxy cho {updated} tài khoản ({mode}, {n_per} Acc / 1 Proxy).")
        return updated

    def update_single_account(self, payload: Dict[str, Any]) -> None:
        acc_id = str(payload.get("id") or "")
        with self._lock:
            target = next((a for a in self.accounts if a["id"] == acc_id), None)
            if not target:
                return
            if "label" in payload and payload["label"] is not None:
                target["label"] = str(payload["label"]).strip()
            if "proxy" in payload and payload["proxy"] is not None:
                target["proxy"] = str(payload["proxy"]).strip()
            if "enabled" in payload and payload["enabled"] is not None:
                target["enabled"] = bool(payload["enabled"])
            if "rawCookie" in payload and str(payload.get("rawCookie") or "").strip():
                target["rawCookie"] = str(payload["rawCookie"]).strip()
                target["healthState"] = "unchecked"
                refreshed = self._hydrate_account_dict(target)
                target.update(refreshed)
            self._sync_cloud_eyes_locked()
            self._save_config_locked()
            self._save_accounts_locked()

    def delete_accounts(self, ids: Optional[List[str]], filter_mode: str = "selected") -> int:
        with self._lock:
            before = len(self.accounts)
            if filter_mode == "all":
                self.accounts.clear()
            elif filter_mode == "invalid":
                self.accounts = [a for a in self.accounts if a["readyForLiveUid"] and a["healthState"] != "dead"]
            else:
                id_set = set(ids or [])
                self.accounts = [a for a in self.accounts if a["id"] not in id_set]
            removed = before - len(self.accounts)
            self._sync_cloud_eyes_locked()
            self._save_config_locked()
            self._save_accounts_locked()
        if removed > 0:
            self.add_log("info", f"Đã xóa {removed} tài khoản khỏi bảng.")
        return removed

    def _resolve_account_proxy(self, acc: Dict[str, Any], cfg: Dict[str, Any], idx: int) -> str:
        mode = str(cfg.get("proxyMode") or "per_account")
        if mode == "direct":
            return ""
        country = str(cfg.get("country") or "VN")
        tag = f"s{idx}_{random.randint(1000, 9999)}"
        if acc.get("proxy"):
            return expand_proxy_template(str(acc["proxy"]), tag, country)
        pool = list(cfg.get("proxyPool") or [])
        if not pool:
            return ""
        if mode == "group_n":
            n_per = max(1, int(cfg.get("accountsPerProxy") or 3))
            chosen = pool[(idx // n_per) % len(pool)]
        else:
            chosen = pool[idx % len(pool)]
        return expand_proxy_template(chosen, tag, country)

    def start_health_check(self, ids: Optional[List[str]] = None) -> int:
        with self._lock:
            has_key = bool(str(self.config.get("apiKey") or "").strip())
            id_set = set(ids or [])
            targets = [a for a in self.accounts if (not id_set or a["id"] in id_set)]
            cfg = dict(self.config)
            if not targets:
                return 0
            if not has_key:
                for t in targets:
                    refreshed = self._hydrate_account_dict(t)
                    t.update(refreshed)
                self._save_accounts_locked()
                ready_cnt = sum(1 for a in targets if a["readyForLiveUid"])
                self.add_log(
                    "ok",
                    f"Đã chấm điểm trường Cookie (Offline 0–100đ) cho {len(targets)} Acc: {ready_cnt}/{len(targets)} Acc đủ trường giữ UID thật. Nhập thêm X-API-Key để xác thực Sống/Chết qua SDK.",
                )
                return len(targets)

        cli = self.get_sdk_client()
        with self._lock:
            for t in targets:
                t["healthState"] = "checking"
                t["healthMessage"] = "Đang kiểm tra..."

        def bg_worker() -> None:
            self.add_log("info", f"Đang chấm điểm & kiểm tra sống/chết qua SDK cho {len(targets)} tài khoản...")
            max_w = max(1, min(10, int(cfg.get("concurrency") or 5)))

            def check_one(idx_acc: tuple[int, Dict[str, Any]]) -> None:
                idx, acc = idx_acc
                try:
                    ev = evaluate_cookie(acc["rawCookie"])
                    px = self._resolve_account_proxy(acc, cfg, idx)
                    res = cli.get_account_profile(
                        country=str(cfg.get("country") or "VN"),
                        cookie=ev["normalizedCookie"],
                        proxy=px,
                        account_id=f"chk_{ev['uid'] or acc['id']}",
                    )
                    alive = bool(res.get("alive"))
                    with self._lock:
                        acc["lastCheckedAt"] = now_hms()
                        if alive:
                            acc["healthState"] = "alive"
                            if res.get("username"):
                                acc["username"] = str(res["username"])
                            if res.get("userId") and str(res["userId"]) != "0":
                                acc["uid"] = str(res["userId"])
                            if res.get("shopId") and str(res["shopId"]) != "0":
                                acc["shopId"] = str(res["shopId"])
                            ev_ok = evaluate_cookie(acc["rawCookie"], health_state="alive")
                            acc.update({k: ev_ok[k] for k in ("effectiveScore", "scoreGrade", "readyForLiveUid", "presentFields", "missingFields", "fieldNote")})
                            acc["healthMessage"] = f"Sống ({acc['effectiveScore']}/100đ)"
                        else:
                            acc["healthState"] = "dead"
                            ev_dead = evaluate_cookie(acc["rawCookie"], health_state="dead")
                            acc["effectiveScore"] = ev_dead["effectiveScore"]
                            acc["scoreGrade"] = ev_dead["scoreGrade"]
                            acc["healthMessage"] = "Hết hạn / Chưa đăng nhập"
                except Exception as exc:
                    with self._lock:
                        acc["healthState"] = "error"
                        acc["lastCheckedAt"] = now_hms()
                        acc["healthMessage"] = str(exc)[:110]

            with ThreadPoolExecutor(max_workers=max_w) as pool:
                list(pool.map(check_one, enumerate(targets)))

            with self._lock:
                self._save_accounts_locked()
                alive_cnt = sum(1 for a in targets if a["healthState"] == "alive")
                dead_cnt = sum(1 for a in targets if a["healthState"] == "dead")
            self.add_log("ok", f"Kiểm tra xong {len(targets)} Acc: {alive_cnt} Sống • {dead_cnt} Hết hạn.")

        threading.Thread(target=bg_worker, daemon=True).start()
        return len(targets)

    def inspect_live_target(self, override_target: Optional[str] = None, reset_baseline: bool = False, source: str = "manual") -> Dict[str, Any]:
        with self._lock:
            if override_target is not None and str(override_target).strip():
                self.config["liveTarget"] = str(override_target).strip()
                self._save_config_locked()
            target = str(self.config.get("liveTarget") or "").strip()
            country = str(self.config.get("country") or "VN")
            mon_px = str(self.config.get("monitorProxy") or "").strip()
            if not mon_px and self.config.get("proxyPool") and self.config.get("proxyMode") != "direct":
                mon_px = str(self.config["proxyPool"][0])
            mon_px = expand_proxy_template(mon_px, f"mon_{random.randint(100,999)}", country)
            alive_acc = next((a for a in self.accounts if a["readyForLiveUid"] and a["healthState"] != "dead"), None)
            mon_ck = alive_acc["normalizedCookie"] if alive_acc else ""
            if reset_baseline:
                self.baseline_metric = None
                self.live_history.clear()

        if not target:
            raise ValueError("Chưa nhập Link Shopee Live hoặc Session ID cần theo dõi.")

        cli = self.get_sdk_client()
        kwargs: Dict[str, Any] = {"country": country, "proxy": mon_px, "cookie": mon_ck}
        if target.isdigit():
            kwargs["session_id"] = target
        else:
            kwargs["live_url"] = target

        data = cli.get_live_session_detail(**kwargs)
        sid = str(data.get("sessionId") or (target if target.isdigit() else ""))
        vc = int(data.get("viewerCount") or 0)
        mc = int(data.get("memberCnt") or 0)
        lc = int(data.get("likeCnt") or 0)
        is_term = bool(data.get("isTerminate"))

        with self._lock:
            if self.baseline_metric is None or (sid and self.baseline_metric.get("sessionId") != sid):
                self.baseline_metric = {
                    "time": now_hms(),
                    "sessionId": sid,
                    "viewerCount": vc,
                    "memberCnt": mc,
                    "likeCnt": lc,
                }

            base = self.baseline_metric
            snap = {
                "time": now_hms(),
                "timestampMs": int(time.time() * 1000),
                "sessionId": sid,
                "roomId": str(data.get("roomId") or ""),
                "title": str(data.get("title") or ""),
                "nickname": str(data.get("nickname") or ""),
                "country": str(data.get("country") or country),
                "isTerminate": is_term,
                "status": int(data.get("status") or (2 if is_term else 1)),
                "viewerCount": vc,
                "memberCnt": mc,
                "likeCnt": lc,
                "maxWsCcu": max(self.highest_ws_ccu, vc),
                "activeSdkHolders": self.active_holders,
                "deltaViewer": vc - int(base.get("viewerCount") or 0),
                "deltaMember": mc - int(base.get("memberCnt") or 0),
                "deltaLike": lc - int(base.get("likeCnt") or 0),
                "primaryPlayUrl": str(data.get("primaryPlayUrl") or ""),
                "httpStatus": int(data.get("httpStatus") or 200),
                "source": source,
            }
            self.latest_metric = snap
            self.live_history.append(snap)
            if len(self.live_history) > 120:
                self.live_history = self.live_history[-120:]

        if source == "manual":
            badge = "ĐÃ KẾT THÚC" if is_term else "ĐANG PHÁT LIVE"
            self.add_log(
                "ok",
                f"Phòng #{sid} ({snap['nickname']}) [{badge}] • Mắt API: {vc} • Tổng vào: {mc} • Tim: {lc}",
            )
        return snap

    def set_live_monitor(self, enable: bool, interval_sec: Optional[int] = None) -> None:
        with self._lock:
            if interval_sec is not None:
                self.config["monitorIntervalSec"] = max(3, min(120, int(interval_sec)))
                self._save_config_locked()

            if not enable:
                if self.is_monitoring:
                    self.is_monitoring = False
                    self._monitor_stop.set()
                    self.add_log("info", "Đã dừng tự động theo dõi chỉ số phòng Live.")
                return

            if self.is_monitoring:
                return

            self.is_monitoring = True
            self._monitor_stop.clear()

        def poll_loop() -> None:
            self.add_log("info", f"Bắt đầu đếm chỉ số phòng Live thời gian thực mỗi {self.config['monitorIntervalSec']}s.")
            while not self._monitor_stop.is_set():
                try:
                    self.inspect_live_target(source="poll")
                except Exception as exc:
                    self.add_log("warn", f"Đếm chỉ số Live tạm trễ: {str(exc)[:110]}")
                wait_s = max(3, int(self.config.get("monitorIntervalSec") or 10))
                if self._monitor_stop.wait(wait_s):
                    break

        threading.Thread(target=poll_loop, daemon=True).start()

    def toggle_or_start_run(self) -> None:
        with self._lock:
            if self.is_running:
                self.is_paused = not self.is_paused
                self.add_log(
                    "info",
                    "Đã tạm dừng phát lệnh mới (các luồng đang giữ WS vẫn hoàn thành nốt)."
                    if self.is_paused
                    else "Đã tiếp tục chạy luồng xem Live.",
                )
                return

            target = str(self.config.get("liveTarget") or "").strip()
            if not target:
                raise ValueError("Vui lòng nhập Link Shopee Live hoặc Session ID ở Bước 1 trước khi chạy.")
            if not str(self.config.get("apiKey") or "").strip():
                raise ValueError("Vui lòng điền mã X-API-Key trước khi chạy.")

            is_cloud = str(self.config.get("engineMode") or "cloud_server") == "cloud_server"
            enabled_accs = [a for a in self.accounts if a["enabled"]]
            if not enabled_accs:
                raise ValueError("Chưa có Cookie nào đang bật. Mỗi mắt xem bắt buộc 1 Cookie riêng (bao nhiêu Cookie chạy tối đa bấy nhiêu mắt, không bù Guest).")
            if is_cloud:
                has_px = bool(self.config.get("proxyPool")) or any(bool(a.get("proxy")) for a in enabled_accs)
                if not has_px:
                    raise ValueError("Chế độ Cloud Server bắt buộc có ít nhất 1 Proxy (thêm ở Kho Proxy Tab 3 hoặc gán Proxy cho Cookie).")
                self._sync_cloud_eyes_locked()

            self.is_running = True
            self.is_paused = False
            self._run_stop.clear()
            self.session_success = 0
            self.session_fallback_uid0 = 0
            self.session_failed = 0
            self.highest_ws_ccu = 0

        target_fn = self._run_cloud_orchestrator if is_cloud else self._run_orchestrator
        threading.Thread(target=target_fn, daemon=True).start()

    def stop_run(self) -> None:
        cloud_job_id = ""
        api_key = ""
        signer_url = ""
        with self._lock:
            if not self.is_running:
                return
            self.is_paused = False
            self._run_stop.set()
            cloud_job_id = self.active_cloud_job_id
            api_key = str(self.config.get("apiKey") or "").strip()
            signer_url = str(self.config.get("signerUrl") or "https://vip-sign.minmintool.site").rstrip("/")
        if cloud_job_id and api_key:
            self.add_log("warn", f"Đang gửi lệnh dừng Eco Job {cloud_job_id} lên máy chủ qua SDK...")
            def _do_stop() -> None:
                try:
                    self.get_sdk_client().stop_eco_live_buff(job_id=cloud_job_id)
                except Exception:
                    self._cloud_http_call(signer_url, api_key, f"/api/v1/live-buff/jobs/{cloud_job_id}/stop", "POST", {})
            threading.Thread(target=_do_stop, daemon=True).start()
        else:
            self.add_log("warn", "Đang dừng phiên chạy (chờ các kết nối hiện tại đóng sạch)...")

    def _cloud_http_call(self, signer_url: str, api_key: str, path: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{signer_url}{path}"
        data_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            url,
            data=data_bytes,
            method=method,
            headers={
                "X-API-Key": api_key,
                "Content-Type": "application/json",
                "User-Agent": "MinShopee-Live-Client/1.1",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                return raw
        except urllib.error.HTTPError as he:
            err_body = he.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(err_body)
                msg = parsed.get("message") or parsed.get("error") or err_body
            except Exception:
                msg = err_body or f"HTTP {he.code}"
            raise RuntimeError(str(msg))

    def _run_cloud_orchestrator(self) -> None:
        seen_log_count = 0
        try:
            with self._lock:
                cfg = dict(self.config)
                enabled_accs = [a for a in self.accounts if a["enabled"]]
            signer_url = str(cfg.get("signerUrl") or "https://vip-sign.minmintool.site").rstrip("/")
            api_key = str(cfg.get("apiKey") or "").strip()

            cookie_lines: List[str] = []
            for a in enabled_accs:
                ev = evaluate_cookie(a["rawCookie"], health_state=a.get("healthState", "unchecked"))
                ck = ev["normalizedCookie"]
                px = str(a.get("proxy") or "").strip()
                lbl = str(a.get("label") or a.get("username") or "").strip()
                if lbl and px:
                    cookie_lines.append(f"{lbl} | {ck} | {px}")
                elif px:
                    cookie_lines.append(f"{ck} | {px}")
                else:
                    cookie_lines.append(ck)

            cli = self.get_sdk_client()
            p_mode = "shared_pool" if cfg.get("proxyMode") == "direct" else str(cfg.get("proxyMode") or "per_account")
            if not cookie_lines:
                raise RuntimeError("Không có Cookie nào đang bật để chạy mắt Live.")
            raw_eyes = int(cfg.get("cloudEyes") or len(cookie_lines))
            v_cnt = max(1, min(len(cookie_lines), len(cookie_lines) if cfg.get("cloudEyesAutoAll", True) else raw_eyes))
            selected_cookies = cookie_lines[:v_cnt]
            d_mins = int(cfg.get("cloudDurationMinutes") or 60)

            web_only_cnt = sum(1 for a in enabled_accs[:v_cnt] if "Web+ST" in str(a.get("sourceType") or ""))
            if web_only_cnt > 0:
                self.add_log(
                    "warn",
                    f"Cảnh báo: Có {web_only_cnt}/{v_cnt} Cookie là phiên Trình duyệt Web (thiếu shopee_token App Mobile) — Shopee Live thường không cộng mắt cho Cookie Web, khuyên dùng Cookie App Mobile!",
                )

            self.add_log("info", f"Đang gọi API Tiết Kiệm (start_eco_live_buff): {v_cnt} mắt ({v_cnt}/{len(cookie_lines)} Cookie, 1:1 không bù Guest) × {d_mins} phút...")
            eco_data = cli.start_eco_live_buff(
                live_url=str(cfg.get("liveTarget") or "").strip(),
                country=str(cfg.get("country") or "VN"),
                viewer_count=v_cnt,
                duration_minutes=d_mins,
                cookies=selected_cookies,
                proxies=list(cfg.get("proxyPool") or []),
                proxy_mode=p_mode,
                accounts_per_proxy=int(cfg.get("accountsPerProxy") or 3),
                allow_guest_fill=False,
                send_like=bool(cfg.get("sendLike", False)),
            )
            job = (eco_data.get("job") if isinstance(eco_data, dict) else None) or {}
            job_id = str(job.get("jobId") or "")
            if not job_id:
                raise RuntimeError("Máy chủ Cloud không trả về mã jobId hợp lệ.")

            with self._lock:
                self.active_cloud_job_id = job_id
                self.cloud_signs_per_hour = int(job.get("signsPerViewerHour") or 7)
                for a in enabled_accs[: int(job.get("targetEyes") or 0)]:
                    a["runState"] = "running"
                    a["runSummary"] = f"Eco #{job_id} ({job.get('durationMinutes')}p)"

            self.add_log(
                "ok",
                f"Đã chạy API Tiết Kiệm Job {job_id}: {job.get('targetEyes')} mắt × {job.get('durationMinutes')} phút (Trọn gói {job.get('totalSignsCharged')} lượt ký).",
            )

            while not self._run_stop.is_set():
                if self._run_stop.wait(2.5):
                    break
                try:
                    j_data = cli.get_eco_live_buff_status(job_id=job_id) or {}
                except Exception as poll_exc:
                    self.add_log("warn", f"Đọc tiến trình Cloud tạm trễ: {poll_exc}")
                    continue

                j_logs = j_data.get("logs") or []
                if len(j_logs) > seen_log_count:
                    for lg in j_logs[seen_log_count:]:
                        lv = str(lg.get("level") or "INFO").upper()
                        mapped = "ok" if lv == "SUCCESS" else ("warn" if lv == "WARN" else ("error" if lv == "ERROR" else "info"))
                        self.add_log(mapped, f"[{job_id}] {lg.get('message')}")
                    seen_log_count = len(j_logs)

                act_ws = int(j_data.get("activeWs") or 0)
                real_ws = int(j_data.get("realUidWs") or 0)
                guest_ws = int(j_data.get("guestFallbackWs") or 0)
                fail_sl = int(j_data.get("failedSlots") or 0)
                max_ccu = int(j_data.get("maxWsCcu") or 0)
                vc = int(j_data.get("viewerCount") or 0)
                mc = int(j_data.get("memberCnt") or 0)
                lc = int(j_data.get("likeCnt") or 0)
                sid = str(j_data.get("sessionId") or "")

                with self._lock:
                    self.active_holders = act_ws
                    self.session_success = max(self.session_success, real_ws + guest_ws, int(j_data.get("peakActiveWs") or 0))
                    self.session_fallback_uid0 = guest_ws
                    self.session_failed = fail_sl
                    if max_ccu > self.highest_ws_ccu:
                        self.highest_ws_ccu = max_ccu

                    if sid or vc > 0 or mc > 0:
                        if self.baseline_metric is None:
                            self.baseline_metric = {"time": now_hms(), "sessionId": sid, "viewerCount": vc, "memberCnt": mc, "likeCnt": lc}
                        base = self.baseline_metric
                        snap = {
                            "time": now_hms(),
                            "timestampMs": int(time.time() * 1000),
                            "sessionId": sid,
                            "roomId": str(j_data.get("roomId") or ""),
                            "title": str(j_data.get("title") or ""),
                            "nickname": str(j_data.get("nickname") or "Cloud Live"),
                            "country": str(j_data.get("country") or "VN"),
                            "isTerminate": bool(j_data.get("isTerminate")),
                            "status": 2 if j_data.get("isTerminate") else 1,
                            "viewerCount": vc,
                            "memberCnt": mc,
                            "likeCnt": lc,
                            "maxWsCcu": max(self.highest_ws_ccu, vc),
                            "activeSdkHolders": act_ws,
                            "deltaViewer": vc - int(base.get("viewerCount") or 0),
                            "deltaMember": mc - int(base.get("memberCnt") or 0),
                            "deltaLike": lc - int(base.get("likeCnt") or 0),
                            "source": "cloud",
                        }
                        self.latest_metric = snap
                        self.live_history.append(snap)
                        if len(self.live_history) > 120:
                            self.live_history = self.live_history[-120:]

                st_code = str(j_data.get("status") or "RUNNING").upper()
                if st_code != "RUNNING":
                    self.add_log("ok", f"Job Cloud {job_id} kết thúc với trạng thái: {st_code} ({j_data.get('stopReason') or 'Hoàn tất'}).")
                    break
        except Exception as exc:
            self.add_log("error", f"Cloud Live Buff dừng do lỗi: {exc}")
        finally:
            with self._lock:
                self.is_running = False
                self.is_paused = False
                self.active_holders = 0
                self.active_cloud_job_id = ""
                for a in self.accounts:
                    if a.get("runState") == "running":
                        a["runState"] = "ok"
                        a["runSummary"] = "Hoàn tất Cloud"
                self._save_accounts_locked()

    def _run_orchestrator(self) -> None:
        auto_mon = False
        try:
            cli = self.get_sdk_client()
            try:
                self.inspect_live_target(reset_baseline=(self.baseline_metric is None), source="manual")
            except Exception as exc:
                self.add_log("warn", f"Đọc thông tin phòng trước khi chạy: {str(exc)[:110]}")

            if not self.is_monitoring:
                self.set_live_monitor(True)
                auto_mon = True

            round_num = 0
            while not self._run_stop.is_set():
                round_num += 1
                with self._lock:
                    cfg = dict(self.config)
                    enabled_accs = [a for a in self.accounts if a["enabled"]]

                workers = max(1, min(100, int(cfg.get("concurrency") or 5)))

                if not enabled_accs:
                    break
                self.add_log(
                    "info",
                    f"[Đợt {round_num}] Khởi chạy {len(enabled_accs)} tài khoản ({workers} luồng • giữ {cfg['watchSeconds']}s • 1 Cookie = 1 mắt)...",
                )
                items = list(enumerate(enabled_accs))

                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [pool.submit(self._execute_single_slot, cli, cfg, idx, acc, workers) for idx, acc in items]
                    for fut in futures:
                        try:
                            fut.result()
                        except Exception:
                            pass

                if cfg.get("runMode") != "continuous_loop" or self._run_stop.is_set():
                    break

                self.add_log("info", f"Hoàn tất đợt {round_num}. Nghỉ 3s trước khi lặp vòng giữ mắt tiếp theo...")
                if self._run_stop.wait(3.0):
                    break

            try:
                self.inspect_live_target(source="poll")
            except Exception:
                pass

            self.add_log(
                "ok",
                f"Hoàn tất phiên chạy: Thành công {self.session_success} • Rớt Guest(uid=0) {self.session_fallback_uid0} • Lỗi {self.session_failed} • Đỉnh WS CCU: {self.highest_ws_ccu}.",
            )
        except Exception as exc:
            self.add_log("error", f"Phiên chạy dừng do lỗi: {exc}")
        finally:
            if auto_mon:
                self.set_live_monitor(False)
            with self._lock:
                self.is_running = False
                self.is_paused = False
                self.active_holders = 0
                for a in self.accounts:
                    if a.get("runState") == "running":
                        a["runState"] = "idle"
                        a["runSummary"] = "Đã dừng"
                self._save_accounts_locked()

    def _execute_single_slot(
        self,
        cli: MinSignClient,
        cfg: Dict[str, Any],
        idx: int,
        acc: Optional[Dict[str, Any]],
        workers: int,
    ) -> None:
        while self.is_paused and not self._run_stop.is_set():
            time.sleep(0.25)
        if self._run_stop.is_set():
            return

        if idx > 0:
            delay_s = ((idx % max(1, workers)) * 0.16) + random.uniform(0.02, 0.12)
            if self._run_stop.wait(delay_s):
                return

        target = str(cfg.get("liveTarget") or "").strip()
        country = str(cfg.get("country") or "VN")
        watch_sec = int(cfg.get("watchSeconds") or 20)

        if acc is not None:
            who = acc.get("username") or (f"UID {acc['uid']}" if acc.get("uid") else f"Acc #{idx + 1}")
            px = self._resolve_account_proxy(acc, cfg, idx)
            ev = evaluate_cookie(acc["rawCookie"], health_state=acc.get("healthState", "unchecked"))
            ck_str = ev["normalizedCookie"]
            acc_id = f"live_u_{ev['uid'] or acc['id']}"
            with self._lock:
                acc["normalizedCookie"] = ck_str
                acc["runState"] = "running"
                acc["runSummary"] = f"Đang giữ WS ({watch_sec}s)..."
        else:
            who = f"Guest #{idx + 1}"
            pool = list(cfg.get("proxyPool") or [])
            raw_px = pool[idx % len(pool)] if (pool and cfg.get("proxyMode") != "direct") else ""
            px = expand_proxy_template(raw_px, f"g{idx}_{random.randint(1000,9999)}", country)
            ck_str = ""
            acc_id = ""

        with self._lock:
            self.active_holders += 1

        try:
            call_kwargs: Dict[str, Any] = {
                "proxy": px,
                "cookie": ck_str,
                "watch_seconds": watch_sec,
                "simulate_wait": bool(cfg.get("simulateWait", True)),
                "connect_ws": bool(cfg.get("connectWs", True)),
                "pull_stream": bool(cfg.get("pullStream", True)),
                "report_heartbeat": bool(cfg.get("reportHeartbeat", True)),
                "send_exit": bool(cfg.get("sendExit", True)),
                "send_like": bool(cfg.get("sendLike", False)),
                "like_count": int(cfg.get("likeCount") or 2),
                "bypass_stream_proxy": bool(cfg.get("bypassStreamProxy", True)),
                "stream_lite_mode": bool(cfg.get("streamLiteMode", True)),
                "country": country,
                "account_id": acc_id,
            }
            if target.isdigit():
                call_kwargs["session_id"] = target
            else:
                call_kwargs["live_url"] = target

            res = cli.buff_live_view(**call_kwargs)
            ok = bool(res.get("success"))
            join_st = int(res.get("joinStatus") or 0)
            ws_conn = bool(res.get("wsConnected"))
            ws_ccu = int(res.get("wsCcu") or 0)
            ws_hb = int(res.get("wsHeartbeats") or 0)
            fallback = str(res.get("wsAuthFallback") or "")
            elapsed_ms = int(res.get("elapsedMs") or 0)
            vc = int(res.get("viewerCount") or 0)
            mc = int(res.get("memberCnt") or 0)
            err_msg = str(res.get("errMsg") or res.get("wsError") or "")

            with self._lock:
                if ws_ccu > self.highest_ws_ccu:
                    self.highest_ws_ccu = ws_ccu
                if self.latest_metric and ws_ccu > int(self.latest_metric.get("maxWsCcu") or 0):
                    self.latest_metric["maxWsCcu"] = ws_ccu

                if ok:
                    self.session_success += 1
                    if fallback:
                        self.session_fallback_uid0 += 1
                else:
                    self.session_failed += 1

                if acc is not None:
                    acc["lastWsCcu"] = ws_ccu
                    acc["lastWsHeartbeats"] = ws_hb
                    acc["lastWsFallback"] = fallback
                    if ok and not fallback:
                        acc["runState"] = "ok"
                        acc["totalSuccessRuns"] = int(acc.get("totalSuccessRuns") or 0) + 1
                        acc["runSummary"] = f"OK • UID Thật • WS CCU:{ws_ccu} • HB:{ws_hb}"
                    elif ok and fallback:
                        acc["runState"] = "fallback_guest"
                        acc["totalFallbackRuns"] = int(acc.get("totalFallbackRuns") or 0) + 1
                        acc["runSummary"] = f"Rớt Guest uid=0 ({fallback}) • CCU:{ws_ccu}"
                    else:
                        acc["runState"] = "failed"
                        acc["totalFailedRuns"] = int(acc.get("totalFailedRuns") or 0) + 1
                        acc["runSummary"] = f"Lỗi: {(err_msg or f'HTTP {join_st}')[:75]}"

            if ok and not fallback:
                self.add_log(
                    "ok",
                    f"[{who}] Hoàn tất ({elapsed_ms/1000:.1f}s) • Giữ UID thật • WS={ws_conn} (CCU:{ws_ccu}, HB:{ws_hb}, Mắt:{vc}, Vào:{mc})",
                )
            elif ok:
                self.add_log(
                    "warn",
                    f"[{who}] Đã xem ({elapsed_ms/1000:.1f}s) nhưng rớt về Guest uid=0 ({fallback}) — Kiểm tra lại SPC_ST!",
                )
            else:
                self.add_log("error", f"[{who}] Thất bại (HTTP {join_st}): {err_msg[:110]}")

        except Exception as exc:
            with self._lock:
                self.session_failed += 1
                if acc is not None:
                    acc["runState"] = "failed"
                    acc["totalFailedRuns"] = int(acc.get("totalFailedRuns") or 0) + 1
                    acc["runSummary"] = f"Lỗi: {str(exc)[:75]}"
            self.add_log("error", f"[{who}] Lỗi SDK: {str(exc)[:120]}")
        finally:
            with self._lock:
                self.active_holders = max(0, self.active_holders - 1)


state = LiveClientAppState()
app = Flask(__name__, static_folder=None)
logging.getLogger("werkzeug").setLevel(logging.ERROR)


@app.get("/")
def serve_index() -> Any:
    return send_from_directory(str(resolve_ui_dir()), "index.html")


@app.get("/<path:asset_path>")
def serve_assets(asset_path: str) -> Any:
    return send_from_directory(str(resolve_ui_dir()), asset_path)


@app.get("/api/state")
def api_get_state() -> Any:
    since = int(request.args.get("since") or 0)
    return jsonify({"ok": True, "data": state.get_state_snapshot(since)})


@app.post("/api/config")
def api_update_config() -> Any:
    body = request.get_json(silent=True) or {}
    state.update_config(body)
    return jsonify({"ok": True, "data": state.get_state_snapshot()})


@app.post("/api/key/check")
def api_check_key() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        state.update_config(body)
        info = state.check_api_key()
        return jsonify({"ok": True, "keyInfo": info, "data": state.get_state_snapshot()})
    except Exception as exc:
        state.add_log("error", str(exc))
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/accounts/import")
def api_import_accounts() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        cnt = state.import_accounts(
            accounts_text=str(body.get("accountsText") or ""),
            proxies_text=str(body.get("proxiesText") or ""),
            proxy_mode=str(body.get("proxyMode") or "per_account"),
            accounts_per_proxy=int(body.get("accountsPerProxy") or 3),
            replace_existing=bool(body.get("replaceExisting", False)),
        )
        return jsonify({"ok": True, "imported": cnt, "data": state.get_state_snapshot()})
    except Exception as exc:
        state.add_log("error", str(exc))
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/accounts/assign-proxy")
def api_assign_proxy() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        px_list = split_clean_lines(str(body.get("proxiesText") or ""))
        cnt = state.assign_proxies(
            ids=body.get("ids"),
            proxies_list=px_list,
            mode=str(body.get("proxyMode") or "per_account"),
            accounts_per_proxy=int(body.get("accountsPerProxy") or 3),
        )
        return jsonify({"ok": True, "updated": cnt, "data": state.get_state_snapshot()})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/accounts/update")
def api_update_account() -> Any:
    body = request.get_json(silent=True) or {}
    state.update_single_account(body)
    return jsonify({"ok": True, "data": state.get_state_snapshot()})


@app.post("/api/accounts/delete")
def api_delete_accounts() -> Any:
    body = request.get_json(silent=True) or {}
    removed = state.delete_accounts(body.get("ids"), str(body.get("filterMode") or "selected"))
    return jsonify({"ok": True, "removed": removed, "data": state.get_state_snapshot()})


@app.post("/api/accounts/check-health")
def api_check_health() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        cnt = state.start_health_check(body.get("ids"))
        return jsonify({"ok": True, "started": cnt, "data": state.get_state_snapshot()})
    except Exception as exc:
        state.add_log("error", str(exc))
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/live/inspect")
def api_inspect_live() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        if body:
            state.update_config({k: v for k, v in body.items() if k in ("apiKey", "country", "liveTarget", "monitorProxy")})
        snap = state.inspect_live_target(
            override_target=body.get("liveTarget"),
            reset_baseline=bool(body.get("resetBaseline", False)),
            source="manual",
        )
        return jsonify({"ok": True, "snapshot": snap, "data": state.get_state_snapshot()})
    except Exception as exc:
        state.add_log("error", str(exc))
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/live/monitor")
def api_toggle_monitor() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        if "liveTarget" in body:
            state.update_config({"liveTarget": body.get("liveTarget")})
        state.set_live_monitor(bool(body.get("enable", False)), body.get("intervalSec"))
        return jsonify({"ok": True, "data": state.get_state_snapshot()})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/run/toggle")
def api_run_toggle() -> Any:
    try:
        body = request.get_json(silent=True) or {}
        state.update_config(body)
        state.toggle_or_start_run()
        return jsonify({"ok": True, "data": state.get_state_snapshot()})
    except Exception as exc:
        state.add_log("error", str(exc))
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/run/stop")
def api_run_stop() -> Any:
    state.stop_run()
    return jsonify({"ok": True, "data": state.get_state_snapshot()})


@app.post("/api/logs/clear")
def api_clear_logs() -> Any:
    state.clear_logs()
    return jsonify({"ok": True, "data": state.get_state_snapshot()})


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def open_browser_app_fallback(url: str) -> None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for exe in candidates:
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1220,740"])
                return
            except Exception:
                pass
    webbrowser.open(url)


def parse_cli_port() -> int:
    for i, arg in enumerate(sys.argv):
        if arg == "--port" and i + 1 < len(sys.argv):
            try:
                p = int(sys.argv[i + 1])
                if 1024 <= p <= 65535:
                    return p
            except ValueError:
                pass
    return find_free_port()


def main() -> None:
    port = parse_cli_port()
    url = f"http://127.0.0.1:{port}/"
    threading.Thread(
        target=lambda: app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False, threaded=True),
        daemon=True,
    ).start()

    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)

    if "--headless" in sys.argv:
        if sys.stdout is not None:
            print(f"RUNNING_AT={url}", flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return

    try:
        import webview  # type: ignore

        webview.create_window(
            "MinShopee Live — SDK v2.4.0",
            url,
            width=1220,
            height=740,
            min_size=(960, 620),
        )
        webview.start()
    except Exception as exc:
        state.add_log("warn", f"Chuyển sang cửa sổ trình duyệt độc lập ({exc})")
        open_browser_app_fallback(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
