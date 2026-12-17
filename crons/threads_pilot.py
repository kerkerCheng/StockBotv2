"""選用的單一公開帳號試讀。沿用 Daily、pending leads 與 harvest 收據。"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from engine_b import leads

SOURCE = "threads:klu_jfk"
TOKEN = "STOCKBOT_KLU_THREADS_TOKEN"
LIMIT = 25


def harvest(store, *, now=None, get=None):
    token = os.environ.get(TOKEN, "").strip()
    if not token:
        return
    now = now or datetime.now(timezone.utc)
    state = leads.get_source_state(store, SOURCE)
    if state.get("attempt") and now - datetime.fromisoformat(state["attempt"]) < timedelta(days=7):
        return
    import requests

    stamp = now.isoformat()
    reason, new, skipped, total, more = "fetch_failed", 0, 0, 0, False
    try:
        response = (get or requests.get)(
            "https://graph.threads.com/v1.0/profile_posts",
            params={"username": "klu_jfk", "fields": "id,username,text,timestamp,permalink", "limit": LIMIT,
                    "since": int((now - timedelta(days=7)).timestamp())},
            headers={"Authorization": f"Bearer {token}"}, timeout=(4, 12), allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("非成功回應")
        reason = "parse_failed"
        payload = response.json()
        if "error" in payload or not isinstance(payload.get("data"), list):
            raise ValueError("非貼文清單")
        total = len(payload["data"])
        more = bool((payload.get("paging") or {}).get("next")) or total > LIMIT
        for r in payload["data"][:LIMIT]:
            match = re.fullmatch(r"https://(?:www\.)?threads\.(?:com|net)/@klu_jfk/post/([\w-]+)/?",
                                 str(r.get("permalink")))
            text = r.get("text")
            if (r.get("username") != "klu_jfk" or not match or not isinstance(text, str)
                    or not text.strip() or token in text):
                skipped += 1
                continue
            published = r.get("timestamp")
            if published and datetime.fromisoformat(published).tzinfo is None:
                raise ValueError("發文時間沒有時區")
            _, created = leads.register(store, source=SOURCE, source_class="secondary",
                                        url=f"https://www.threads.com/@klu_jfk/post/{match[1]}",
                                        title=" ".join(text.split())[:180], raw_text=text,
                                        published_at=published or None, seen_at=stamp)
            new += int(created)
        reason = "ok"
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        pass  # 不輸出可能含 token 的 URL、例外或回應
    report = dict(input=total, skipped=skipped, truncated=more)
    leads.set_source_state(store, SOURCE, attempt=stamp, status=reason, new=new, **report)
    leads.record_run(store, source=SOURCE, result=reason, new=new, run_at=stamp, filter_report=report)
