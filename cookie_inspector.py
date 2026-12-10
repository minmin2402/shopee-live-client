"""
Cookie field parser, normalizer, and 0-100 readiness scorer for Shopee Live & Video SDK clients.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple


def _is_numeric_uid(val: str) -> bool:
    s = (val or "").strip()
    if not s or s in ("-", "0"):
        return False
    return s.isdigit() and int(s) > 0


def parse_cookie_pairs(raw: str) -> Tuple[Dict[str, str], List[str]]:
    """Parse raw cookie header, JSON object, or Cookie-Editor JSON array into (kv_map, key_order)."""
    kv: Dict[str, str] = {}
    order: List[str] = []
    s = (raw or "").strip()
    if not s:
        return kv, order

    if s.startswith("[") or s.startswith("{"):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or item.get("key") or "").strip()
                    val = str(item.get("value") if item.get("value") is not None else "").strip()
                    if name:
                        if name not in kv:
                            order.append(name)
                        kv[name] = val
                return kv, order
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    name = str(k).strip()
                    if name:
                        if name not in kv:
                            order.append(name)
                        kv[name] = str(v if v is not None else "").strip()
                return kv, order
        except Exception:
            pass

    for part in s.split(";"):
        p = part.strip()
        if not p or "=" not in p:
            continue
        k, v = p.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k:
            continue
        if k not in kv:
            order.append(k)
        prev = kv.get(k, "")
        if not prev or prev == "-" or (v and v != "-"):
            kv[k] = v

    return kv, order


def evaluate_cookie(raw_cookie: str, health_state: str = "unchecked") -> Dict[str, Any]:
    """
    Evaluate a Shopee cookie string for Live/Video SDK readiness (0-100 points)
    and normalize edge cases such as SPC_U=- when numeric userid is present.
    """
    kv, order = parse_cookie_pairs(raw_cookie)

    def get_ci(target: str) -> str:
        for k, v in kv.items():
            if k.lower() == target.lower():
                return (v or "").strip()
        return ""

    spc_st = get_ci("SPC_ST")
    spc_u = get_ci("SPC_U")
    user_id = get_ci("userid")
    spc_f = get_ci("SPC_F")
    csrf = get_ci("csrftoken")
    spc_t_id = get_ci("SPC_T_ID")
    spc_t_iv = get_ci("SPC_T_IV")
    spc_si = get_ci("SPC_SI")
    shopee_token = get_ci("shopee_token")
    spc_ec = get_ci("SPC_EC")
    username = get_ci("username")
    shop_id = get_ci("shopid")

    auto_patched_uid = False
    if not _is_numeric_uid(spc_u) and _is_numeric_uid(user_id):
        spc_u = user_id
        patched_found = False
        for k in list(kv.keys()):
            if k.lower() == "spc_u":
                kv[k] = user_id
                patched_found = True
        if not patched_found:
            kv["SPC_U"] = user_id
            order.append("SPC_U")
        auto_patched_uid = True

    rebuilt: List[str] = []
    seen_lower = set()
    for k in order:
        kl = k.lower()
        if kl in seen_lower:
            continue
        seen_lower.add(kl)
        if kl == "spc_u" and _is_numeric_uid(spc_u):
            rebuilt.append(f"SPC_U={spc_u}")
        else:
            rebuilt.append(f"{k}={kv.get(k, '')}")

    normalized_cookie = "; ".join(rebuilt)

    has_spc_st = bool(spc_st) and spc_st != "-" and len(spc_st) > 20
    has_valid_uid = _is_numeric_uid(spc_u)
    has_spc_f = bool(spc_f) and spc_f != "-" and len(spc_f) >= 8
    has_csrf = bool(csrf) and csrf != "-"
    has_token_pair = (bool(spc_t_id) and bool(spc_t_iv)) or bool(shopee_token)
    has_spc_si = bool(spc_si) and spc_si != "-"

    score = 0
    present: List[str] = []
    missing: List[str] = []

    if has_spc_st:
        score += 35
        present.append("SPC_ST")
    else:
        missing.append("SPC_ST")

    if has_valid_uid:
        score += 25
        present.append("SPC_U*" if auto_patched_uid else "SPC_U")
    else:
        missing.append("SPC_U")

    if has_spc_f:
        score += 15
        present.append("SPC_F")
    else:
        missing.append("SPC_F")

    if has_csrf:
        score += 10
        present.append("csrftoken")
    else:
        missing.append("csrftoken")

    if has_token_pair:
        score += 8
        present.append("shopee_token" if shopee_token else "SPC_T_ID")
    else:
        missing.append("SPC_T_ID")

    if has_spc_si:
        score += 7
        present.append("SPC_SI")
    else:
        missing.append("SPC_SI")

    lower_keys = {k.lower() for k in kv.keys()}
    ua_val = get_ci("UA")
    has_true_mobile_auth = (
        bool(shopee_token)
        or "spc_dh" in lower_keys
        or "spc_did" in lower_keys
        or ("shopee" in ua_val.lower())
    )
    has_web_markers = (
        "_sapid" in lower_keys
        or "shopee_webunique_ccd" in lower_keys
        or "ac_cert_d" in lower_keys
        or "spc_sec_si" in lower_keys
        or "ssr-tz" in lower_keys
        or "ds" in lower_keys
        or "_fbp" in lower_keys
        or "_gcl_au" in lower_keys
        or any(k.startswith("_ga") for k in lower_keys)
        or (bool(spc_ec) and spc_ec != "-")
    )
    has_mobile_markers = has_true_mobile_auth or (not has_web_markers and "shopee_app_version" in lower_keys)
    is_web_only_session = has_web_markers and not has_true_mobile_auth

    if has_true_mobile_auth or has_mobile_markers:
        source_type = "App Mobile"
    elif has_web_markers:
        source_type = "Web+ST (Cần App)" if has_spc_st else "Web (Thiếu SPC_ST)"
    else:
        source_type = "Cookie Chuẩn" if has_spc_st else "Thiếu Phiên"

    if is_web_only_session and score > 62:
        score = 62

    structure_score = max(0, min(100, score))
    ready_for_uid = has_spc_st and has_valid_uid and not is_web_only_session

    if health_state == "dead":
        effective_score = 0
        grade = "Hết hạn / Die"
    else:
        effective_score = structure_score
        if not has_spc_st:
            grade = "Thiếu SPC_ST (Rớt uid=0)"
        elif not has_valid_uid:
            grade = "Thiếu UID (Rớt uid=0)"
        elif is_web_only_session:
            grade = "Cookie Web (Khó lên mắt)"
        elif effective_score >= 85:
            grade = "Chuẩn Live Mobile"
        else:
            grade = "Đủ Trường Cơ Bản"

    notes: List[str] = []
    if not has_spc_st:
        notes.append("Thiếu SPC_ST: Kết nối WS dễ bị 401 và hạ về Guest uid=0.")
    if not has_valid_uid:
        notes.append("Thiếu SPC_U số: Không định danh được UID tài khoản.")
    if is_web_only_session:
        notes.append("Cookie Trình duyệt Web (thiếu shopee_token App Mobile): Shopee Live thường không cộng mắt cho phiên Web — hãy dùng Cookie App Mobile!")
    if auto_patched_uid:
        notes.append(f"Đã tự động vá SPC_U={spc_u} từ userid.")
    if not has_spc_f:
        notes.append("Thiếu SPC_F: SDK sẽ tự tạo mã máy mới trong Vault.")
    if not notes:
        notes.append("Chuẩn Cookie App Mobile giữ UID thật & cộng mắt Live.")

    return {
        "normalizedCookie": normalized_cookie,
        "uid": spc_u if has_valid_uid else "",
        "username": username,
        "shopId": shop_id,
        "spcF": spc_f,
        "sourceType": source_type,
        "structureScore": structure_score,
        "effectiveScore": effective_score,
        "scoreGrade": grade,
        "readyForLiveUid": ready_for_uid,
        "autoPatchedUid": auto_patched_uid,
        "presentFields": present,
        "missingFields": missing,
        "fieldNote": " ".join(notes),
    }
