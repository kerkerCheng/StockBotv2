"""一次追一個公開問題。沿用原 lead、轉移與等待，沒有第二份待辦。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime
import hashlib
import json
import re
import unicodedata
from urllib.parse import unquote, urlsplit

from .discovery import EARLY, TPE, explicitly_public


_LOCAL_SUFFIXES = frozenset({"localhost", "local", "internal", "lan", "home", "arpa", "localdomain", "corp", "onion"})
# 先取得整個連續詞。全形標點和括號也能是檔名的一部分，不能用看到的前綴代替原件。
_INLINE_URL = re.compile(
    r"""https?://(?:(?![^\w\s/]https?://)[^\s"<>])+""", re.I)
_OUTER_PAIRS = {"'": "'", '"': '"', "<": ">", "(": ")", "[": "]", "（": "）", "【": "】",
                "「": "」", "『": "』", "《": "》", "〈": "〉", "“": "”", "‘": "’", "〔": "〕", "［": "］"}
_CREDENTIAL = re.compile(r"(?:token|secret|password|signature|credential|auth|sig|api[_-]?key)\s*=", re.I)
_PAGE_MARK = re.compile(
    r"[,，;；：:【\[（(｜|](?:pp?\.?\s*\d+(?:[-–—~～]\d+)?|第\s*\d+\s*頁)(?!\d)", re.I)


def has_credential(value):
    return bool(_CREDENTIAL.search(unicodedata.normalize("NFKC", unquote(value))))


def _enclosed_address(match, prefix):
    """外框可能只含網址，也可能包住整段引文。先取得完整範圍，內層同形符號仍是檔名。"""
    # 雙引號及角括號不在 _INLINE_URL 內。單引號可以是網址本身的字元。
    raw = match[0]
    opening = prefix[-1:]
    if opening in {'"', "<"} and match.string[match.end():match.end() + 1] == _OUTER_PAIRS[opening]:
        return raw
    if opening == "'":
        end = raw.rfind("'")
        if end > 0 and not re.match(r"[a-zA-Z0-9]", raw[end + 1:]):
            return raw[:end]
    # 「（公告見 https://…）仍待驗收」的左括號不一定緊鄰網址。
    length = len(raw)
    for opening, closing in _OUTER_PAIRS.items():
        if opening == closing or closing not in raw or prefix.count(opening) <= prefix.count(closing):
            continue
        depth = 0
        for index, char in enumerate(raw):
            if char == opening:
                depth += 1
            elif char == closing:
                if not depth:
                    raw = raw[:index]
                    break
                depth -= 1
    return raw if len(raw) < length else None


def _framed_query_only(bound):
    """只讀框內。參數中的單獨頁碼或代碼清單不能因框外又有頁碼而變短。"""
    # 只認緊接值的單一代碼或清單。已進入引文後再見頁碼不能拿它回推網址。
    field = re.search(r"(?:[?&][^?&=，。；：？！、｜|]+?=|#)[\w%+-]+(?=[^?&#=]*\Z)", bound)
    if not field:
        return False
    mark = _PAGE_MARK.match(bound, field.end())
    if not mark or mark[0][0] not in ",;:，；：｜|":
        return False
    # 如 P3，甲 或 p.3,高力。更長或有標點的說明繼續核對引文。
    return bool(re.fullmatch(r"(?:,[\u3400-\u9fff]{1,2}|，[\u3400-\u9fff]|[,;:][a-zA-Z0-9_-]+)?",
                             bound[mark.end():]))


# 先看完整的右邊界。頁碼只在連著句末附註時切開，檔名中間的 (P3) 並非邊界。
# 說明內的日期、小數、頁碼及 B/B、R&D 這類縮寫仍算內文。缺少界線就保留原件。
_PROSE = r"(?:[^./?#&=<>]|(?<=\d)[./](?=\d)|(?<=[Pp])\.(?=\d)|(?<=[A-Z])[/&](?=[A-Z]))*"
_SENTENCE = re.compile(r"[，。；：？！、｜|]" + _PROSE + r"\Z")
_PAGE_PROSE = re.compile(
    r"(?=[\u3400-\u9fff，。；：？！、｜|]|[A-Z]+[/&][A-Z]+|[,;:](?:.*[\u3400-\u9fff]|\Z))" + _PROSE + r"\Z")


def _without_page_note(text, start, bound, floor):
    end = start + len(bound)
    marks = []
    # 有空格的「第 3 頁」會跨越網址詞尾。原文只用來讀完這個頁碼。
    for mark in _PAGE_MARK.finditer(text, start + floor):
        if mark.start() >= end:
            break
        # 參數與片段可有逗號、冒號及分號清單。不能把值的一部分當作頁碼公開。
        if mark[0][0] in ",;:" and ("?" in text[start:mark.start()] or "#" in text[start:mark.start()]):
            continue
        marks.append(mark)
    # 從句末逐段移除完整的頁碼說明，可同時保留「p.3，…；p.4：…」。
    # 獨立的 (P3) 留給原件，不能因為後面有其他說明而切斷檔名。
    for mark in reversed(marks):
        tail = text[mark.end():end]
        if not tail or _PAGE_PROSE.fullmatch(tail):
            end = mark.start()
    return text[start:end]


# 僅供混寫舊文。只看網址這一段，不從框外的說明、空白、字數或公司名推斷。
# 有獨立欄位就先保護它。未轉義的中文逗號既能列舉值，也能接限定句。
_QUERY_VALUE = re.compile(r"[，、]([\w%+-]+)(?=[，、（(【\[]|,?\Z)")
_CLAUSE = re.compile(r"尚未|仍[待未需須]|還[沒未]|並[無未非]|尚待|有待|未[驗獲經能達取簽]")


def _query_address(head, citation, url, floor):
    if not re.search(r"[?&][^?&=，。；：？！、｜|]+=[\w%+-]+(?:[，、][\w%+-]+)*$", head):
        return head
    end = len(head)
    for part in _QUERY_VALUE.finditer(citation, end):
        if part.start() != end or part.end() > len(url) or _CLAUSE.search(part[1]):
            break
        end = part.end()
    # 原件後另有內文時，不取其中一個詞去改寫已知的網址。
    if end != len(url) and (floor == len(head) or has_credential(head) or head.isascii()):
        return head
    return url[:end]


def _inline_address(match, originals):
    """取一次原串範圍。獨立欄位只保護原件本身，不能把另一條連結截成它的前綴。"""
    text, start, raw = match.string, match.start(), match[0]
    prefix = text[:start]
    closed = _enclosed_address(match, prefix)
    bound = closed or raw
    # 先分出引文範圍，再在引文內取原件。框外任何文字都不參與判斷。
    if closed and (bound.isascii() or _framed_query_only(bound)):
        return bound
    floor = max((len(u) for u in originals if u and bound.startswith(u)), default=0)
    citation = bound
    bound = _without_page_note(text, start, citation, floor)
    framed = closed is not None or len(bound) < len(raw)
    # 英文逗號、分號、括號都可以是路徑或查詢的一部分。只去掉沒有被界定的句尾標點。
    url = bound if framed else bound[:floor] + bound[floor:].rstrip(",;，。；：？！、｜|")
    # 只分開已核網址緊接的獨立中文附註。不拆括號後還有路徑、參數或副檔名的另一份文件。
    tail = url[floor:]
    if (not framed and floor and len(tail) >= 2 and _OUTER_PAIRS.get(tail[0]) == tail[-1]
            and re.search(r"[\u3400-\u9fff]", tail) and not re.search(r"[/#?&=]", tail)):
        return url[:floor]
    sentence = _SENTENCE.search(tail)
    if sentence:
        head = url[:floor + sentence.start()]
        return _query_address(head, citation, url, floor)
    return url


def _separate_source(text, originals):
    """研究入口的既有格式為「日期與頁段 空白 完整網址」。先分欄，純文字才走相容讀取。"""
    label, space, url = text.rpartition(" ")
    if not space or "://" in label or not _INLINE_URL.fullmatch(url):
        return None
    # 原件必須整條相同。舊文可能把別的網址接在標題後，不能拿另一份文件頂替。
    if url in originals:
        return len(label) + 1, url
    # 快速入口只取沒有外框或附註分隔符的獨立詞，不複製混寫讀取的外框清單。
    # 其餘寫法交回同一個引文讀取入口，不因為原件前有一格空白就改變邊界。
    if not re.fullmatch(r"[\w:/?#&=%+~.@-]+", url):
        return None
    return len(label) + 1, url


def inline_links(text, *, originals=()):
    """原訊、標題、引文和遮蔽用同一範圍。只替換網址，其餘文字保留。"""
    if fields := _separate_source(text, originals):
        yield fields
        return
    for match in _INLINE_URL.finditer(text):
        yield match.start(), _inline_address(match, originals)


def document_source(raw, *, originals=()):
    """只替換原件本身，同一句的頁碼和研究限制一起交給閱讀端。"""
    links = inline_links(raw, originals=originals)
    first = next(links, None)
    if first is None:
        return raw, "", ""
    if next(links, None) is not None:
        # 多個超連結不能任意選一個作答。仍保留原有文字。
        return replace_links(raw, lambda _: "〔連結〕"), "", ""
    start, url = first
    prefix, after = raw[:start], raw[start + len(url):]
    boundary = _OUTER_PAIRS.get(prefix[-1:])
    if after and boundary == after[0]:
        prefix, after = prefix[:-1], after[1:]
    elif after and boundary == after[-1] and boundary not in after[:-1] and after[0] in "，。；：？！、｜|,;":
        prefix, after = prefix[:-1], after[:-1]
    return prefix, url, after.strip(" ，。；：？！、｜|,;")


def replace_links(text, render):
    out, last = [], 0
    for start, url in inline_links(text):
        out.extend((text[last:start], render(url)))
        last = start + len(url)
    return "".join((*out, text[last:]))


def public_url(value):
    """只允許一般公開 HTTPS 文件。連結只供人開啟，不在此取件。"""
    if not isinstance(value, str) or re.search(r'[\s\\<>"\x00-\x1f]', value):
        return False
    try:
        u = urlsplit(value)
        return bool(u.scheme == "https" and not u.username and not u.password and not u.port
                    and re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", u.netloc.lower())
                    and u.netloc.split(".")[-1].lower() not in _LOCAL_SUFFIXES
                    and not has_credential(value) and not re.search(r"@|[\x00-\x1f]", unquote(value)))
    except ValueError:
        return False


def public_text(value, *, for_search=False):
    """搜尋提示與公開摘要共用。先辨識公開網址，其他文字不得帶位置或憑證。"""
    if not isinstance(value, str) or not value.strip():
        return False
    text = unquote(value)
    if has_credential(value) or re.search(r"[\x00-\x1f\\@]", unicodedata.normalize("NFKC", text) if for_search else text):
        return False

    # 先在原句逐條辨識連結，最後才正規化其餘文字。全形標點可能正好是兩段之間唯一的分隔。
    def link(url):
        if public_url(url) and "://" not in url[len("https://"):]:
            return " "
        return url

    # 檢查位置時採較嚴格的分界，避免把分號或括號後的本機路徑也當成網址的一部分。
    def split_for_check(match):
        return re.sub(r"[,;()'，。；：？！、（）《》〈〉「」【】｜|]", " ", match[0])

    plain = replace_links(_INLINE_URL.sub(split_for_check, text), link)
    if for_search:
        plain = "／".join(unicodedata.normalize("NFKC", part) for part in plain.split("／"))
    # 只辨識獨立日期，不影響目錄中的日期、檔名、或實際送查及顯示的原文。
    plain = re.sub(r"(?<![a-z0-9_./-])\d{4}/(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?![a-z0-9_./-])",
                   " 日期 ", plain, flags=re.I)
    plain = re.sub(r"</[a-zA-Z][\w-]*>", " ", plain)  # 引文中的結尾標籤留給畫面跳脫。
    if re.search(
        r"(?:file|directed|deep-dive):|library/|[.:~/]/|(?<![\w-])(?:\.[\w-]+)?/[\w.-]"
        r"|/[\w. -]*\.[a-z_]|/\.{1,2}(?:/|$)|%(?:25|2f|5c)", plain, re.I):
        return False
    if not for_search:
        return True
    # 先辨識裸寫主機與網站限定，不能只查帶協定的網址。
    for host in re.findall(r"(?:[a-z0-9_-]+\.)+[a-z0-9_-]+|localhost\b", plain, re.I):
        if host.lower().rsplit(".", 1)[-1] in _LOCAL_SUFFIXES or re.fullmatch(r"(?:\d+\.){3}\d+", host):
            return False
    for host in re.findall(r"""(?:site|domain):\s*([^\s/),;，。；？！、」》!?|'"<>]+)""", plain, re.I):
        if not public_url("https://" + host.rstrip(".")):
            return False
    if "／" in plain:
        # 中文並列號並非目錄分隔。辨識清楚的路徑時限同一片語，不能把下句股票代碼當作副檔名。
        if re.search(r"(?:library|[.:~/／])／|／(?:[\w. -]|\([^()]*\))*\.[a-z]", plain, re.I):
            return False
    if "/" in plain:
        # 檔名可能有括號、空格和中文。先辨識副檔名，再容許中文並列詞。
        if re.search(r"/[^/。!?！？\n]*\.[a-z_]",
                     re.sub(r"(?:site|domain):\s*[\w.-]+", " ", plain, flags=re.I), re.I):
            return False
        # 送查時只許可辨識的日期、比值、縮寫與並列用法。無法區分相對路徑就留在本機。
        plain = re.sub(r"(?<=\d)/(?=\d)|(?<=\s)/(?=\s)|(?<=[\u3400-\u9fff])/(?=[\u3400-\u9fff])", " ", plain)
        plain = re.sub(r"(?<![a-zA-Z0-9_.-])[A-Z0-9-]+(?:/[A-Z0-9-]+)+(?![a-zA-Z0-9_.-])", " ", plain)
        if "/" in plain:
            return False
    return True


def public_research(refs):
    """研究完成仍可交付。是否可以公開，取決於原件和當時與現在的權限。"""
    return (explicitly_public(refs) and refs.get("trace_gap") != "restricted"
            and not refs.get("trace_user_document") and not refs.get("storage_permission")
            and refs.get("trace_access_method") in {None, "official_public_download"}
            and refs.get("trace_storage_permission") in {None, "repo_excerpt"})


def public_access(refs):
    """已解答的題目不再派查或回醒。"""
    return refs.get("trace_gap") != "resolved" and public_research(refs)


def wait_date(watch):
    """日期型必有喚醒日，文件型靠事件，兩者都必須有到期日。"""
    expiry = date.fromisoformat(watch["expires"])
    if expiry.isoformat() != watch["expires"]:
        raise ValueError
    if watch["kind"] != "date" and not watch.get("until"):
        return expiry
    due = date.fromisoformat(watch["until"])
    if due.isoformat() != watch["until"] or due > expiry:
        raise ValueError
    return due


def _event_basis(row, version, watch):
    """只改報告存放位置不重啟事件等待。交接答案仍須核對完整版本。"""
    from . import lead_state

    refs = {k: v for k, v in row["refs"].items() if k != "research_report"}
    return lead_state.digest([version, lead_state.research_version(dict(row, refs=refs)),
                              lead_state.research_wait_version(watch)])


def response_token(basis, attempt):
    return f"{basis[:24]}-{attempt}"


def active(store, watches, now, *, include_questions=False):
    """研究仍須原結論一致。交付可另保留未改、仍公開且有有效等待的問題。"""
    from . import event_watch, lead_state, leads

    day = now.astimezone(TPE).date()
    by_lead, counts = defaultdict(list), Counter()
    for w in watches:
        counts[w.get("watch_id")] += 1
        if w.get("wake_lead") and w.get("status") in {"active", "fired"}:
            by_lead[w["wake_lead"]].append(w)
    rows, skipped = [], Counter()
    for lid, row in store["leads"].items():
        end = (row.get("transitions") or [{}])[-1]
        q = end.get("early")
        if not q or row.get("status") != "parked" or end.get("to") != "parked":
            continue
        refs = row.get("refs") or {}
        changed = refs.get("research_change") != end.get("research_change")
        if (row.get("lead_id") != lid or end.get("research_public", True) is not True or not public_access(refs)
                or refs.get("trace_gap") not in {"not_disclosed", "future_event"}
                or refs["trace_gap"] != end.get("trace_gap")
                or not public_text(end.get("research_change")) or (changed and not include_questions)
                or refs.get("trace_status") not in {"partial", "original_obtained", "isolated_tier_3",
                                                    "tier_1_2_honest_passthrough", "awaiting_named_disclosure"}
                or any(not public_text(q.get(f)) or q[f] != refs.get(f) for f in EARLY)
                or any(not public_url(url) for _, url in inline_links(q["early_source"]))
                or any(re.search("https?://", q.get(k, ""), re.I)
                       for k in ("early_question", "early_disproof", "early_confirm", "next"))
                or ("early_confirm" in q and (not public_text(q["early_confirm"]) or q["early_confirm"] != refs.get("early_confirm")))
                or not public_text(q.get("next")) or q["next"] != refs.get("trace_next_trigger")):
            skipped["限制或原件異動"] += 1
            continue
        matches = by_lead[lid]
        if len(matches) != 1 or matches[0]["status"] != "active":
            skipped["等待已醒或未核"] += 1
            continue
        watch = matches[0]
        hint = (watch.get("poll") or {}).get("query_hint")
        if (not watch.get("watch_id") or counts[watch["watch_id"]] != 1 or hint != q["next"][:200]
                or watch.get("kind") not in event_watch.TRACE_WATCH_KINDS
                or leads.trace_wait_plan(row) != (watch["kind"], sorted(watch.get("entities") or []))):
            skipped["等待條件異動"] += 1
            continue
        try:
            stamp = datetime.fromisoformat(end["at"])
            due = wait_date(watch)
            if stamp.tzinfo is None or stamp > now or due <= day:
                raise ValueError
        except (TypeError, KeyError, ValueError):
            skipped["日期已到或待核"] += 1
            continue
        # 版本包含本次停放與等待，不將舊查核沿用到改版後的問題。
        scope = {k: refs.get(k) for k in ("trace_access_method", "trace_storage_permission", "trace_status",
                                          "trace_original_url", "trace_origin_entity", "trace_original_date")}
        original = {k: row.get(k) for k in ("source", "url", "title", "raw_text", "published_at", "media",
                                             "content_updated_at", "source_class", "company_id", "form_type")}
        raw = json.dumps([lid, original, end, watch["watch_id"], watch.get("until"), watch["expires"],
                          watch.get("kind"), watch.get("entities"), hint, scope], sort_keys=True)
        version = hashlib.sha256(raw.encode()).hexdigest()
        # 舊版的 version 繼續管同一道問題的輪轉。當次派題和回覆另綁定完整原件與等待，
        # 不能以停放時和今天剛好同版，推論中間查核也是同版。
        basis = lead_state.digest([version, lead_state.research_version(row),
                                   lead_state.research_wait_version(watch)])
        checks = [r for r in row.get("early_checks", []) if r["version"] == version]
        last = checks[-1] if checks else None
        try:
            previous = datetime.fromisoformat(last["at"]) if last else stamp
            if (previous.tzinfo is None or not stamp <= previous <= now or
                    (last and (last["action"] not in {"等事件", "續查", "受阻"} or not public_url(last["source"])
                               or not public_text(last["result"]) or not public_text(last["next"])))):
                raise ValueError
        except (TypeError, ValueError, KeyError):
            skipped["追查收據待核"] += 1
            continue
        # 舊等待仍由原登記喚醒。新版「等事件」只對查過的原件有效。
        if last and last["action"] == "等事件":
            todo = ("event_basis" in last and last["event_basis"] != _event_basis(row, version, watch))
        else:
            todo = previous.astimezone(TPE).date() < day if last else refs["trace_gap"] == "not_disclosed"
        attempt = {k: last[k] for k in ("at", "action")} if last else None
        bound = last if last and last.get("basis") == basis else None
        rows.append(dict(lid=lid, question=q, end=end, watch=watch, due=due.isoformat(),
                         last=bound, attempt=attempt, todo=todo and not changed, version=version, basis=basis,
                         token=response_token(basis, len(checks)), order=previous))
    return sorted(rows, key=lambda x: (x["order"], x["lid"])), skipped


def confirmation(question):
    """問清楚何種證據能轉回公司研究。沒有填就顯示查核問句，不冒充原判斷。"""
    return question.get("early_confirm") or "哪份買方原件能指名供應商、用途及放量條件？只有認證或示範時，還缺哪筆採購？"


def tasks(store, watches, now, *, audit_versions=None):
    from .research_evidence import verify_early

    cases, skipped = verify_early(store, watches, now, include_questions=False)
    probes = []
    for x, _ in cases.values():
        if not x["todo"]:
            continue
        if audit_versions is not None:
            # 只在列件當下交給核帳程式，完整版本不進題文、JSON 或排程紀錄。
            audit_versions[x["lid"]] = (x["version"], x["basis"])
        q = x["question"]
        item = dict(lead_id=x["lid"], token=x["token"], question=q["early_question"],
                    confirm=confirmation(q), source=q["early_source"], disproof=q["early_disproof"],
                    next=q["next"], due=x["due"])
        if x["attempt"]:
            item["previous"] = dict(x["attempt"])
            if follow := x.get("followup"):
                item["previous"].update(source=follow["evidence"], result=follow["checked"])
                item["next"] = follow["next"]
            else:
                item["previous"]["unverified"] = True
        probes.append(item)
    return probes, skipped


def record(store, lid, value, *, watches, now):
    """只能用現在仍待查的版本，逐筆留下嘗試。沒有查到不算已查核。"""
    fields = [s.strip() for s in value.split("｜")]
    if len(fields) != 5 or not all(fields):
        raise ValueError("主動追查須為 版本｜續查、等事件或受阻｜公開原件網址｜頁段及結果｜下個可查對象或事件")
    token, action, source, result, follow = fields
    if action not in {"續查", "等事件", "受阻"} or not public_url(source):
        raise ValueError("須分開續查、等事件與受阻，並附公開 HTTPS 原件位置")
    if any(len(x) > 300 or not public_text(x) or re.search(r"https?:", x, re.I)
           for x in (result, follow)):
        raise ValueError("只留公開短句，不帶路徑、聯絡資訊或其他連結")
    from .research_evidence import verify_early

    cases, _ = verify_early(store, watches, now, include_questions=False)
    match, _ = cases.get(lid, (None, None))
    if not match or match["token"] != token or not match["todo"]:
        raise ValueError("問題已改版、等待或權限異動、已查過或尚未輪到")
    if action == "等事件" and not match.get("can_follow"):
        raise ValueError("原件、日期或等待未核，不可停止主動追查")
    row = store["leads"][lid]
    receipt = dict(version=match["version"], basis=match["basis"], at=now.isoformat(),
                   action=action, source=source, result=result, next=follow)
    if action == "等事件":
        receipt["event_basis"] = _event_basis(row, match["version"], match["watch"])
    row.setdefault("early_checks", []).append(receipt)
