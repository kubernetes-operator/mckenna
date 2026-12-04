"""Automatic topic for a new draft (2026-12-04 user request: 토픽 제목·100자평은 초안 생성 때 채워져 있어야 한다).

Deterministic and fact-only: every version, date, ID and name comes from the draft's own table rows
(approved data). Counts are counted, not guessed. No AI call, so it works without an API key and the
weekly CronJob never depends on an external service. Editors can rewrite it or ask the AI for another.
"""
from __future__ import annotations

from itertools import combinations

SUMMARY_MIN, SUMMARY_MAX = 90, 110
TITLE_MAX = 60
CLOSERS = ("업그레이드 일정을 점검하세요.", "운영 버전과 대조해 적용 계획을 세우세요.",
           "세부 내용은 각 항목의 공식 출처에서 확인하세요.", "아래 표의 공식 링크로 확인하세요.")


def _rows(m: dict, key: str) -> list[list[str]]:
    b = next((x for x in m["blocks"] if x["key"] == key), None)
    return [r["cells"] for r in (b or {}).get("rows", []) if r.get("include")]


def _josa(word: str, pair: tuple[str, str]) -> str:
    """은/는, 이/가 after a word (digits read in Korean; Latin letters treated as vowel-final)."""
    last = word.rstrip()[-1:] if word.strip() else ""
    if "가" <= last <= "힣":
        return pair[0] if (ord(last) - 0xAC00) % 28 else pair[1]
    if last.isdigit():
        return pair[0] if last in "013678" else pair[1]  # 영 일 삼 육 칠 팔 = 받침
    return pair[1]


def _fit(sentences: list[list[str]], must: int) -> str:
    """sentences = variants per sentence (longest first). The first `must` sentences are always kept;
    the rest and the closers are chosen so the text lands in 90~110 chars, preferring more facts."""
    from itertools import product
    cands = []
    req, opt = sentences[:must], sentences[must:]
    for n in range(len(opt), -1, -1):
        for keep in combinations(opt, n):
            for pick in product(*req, *keep):
                base = " ".join(pick)
                for k in range(0, 3):
                    for cl in combinations(CLOSERS, k):
                        text = " ".join(x for x in (base, *cl) if x)
                        cands.append((n, sum(len(x) for x in pick), -k, text))
    ok = [c for c in cands if SUMMARY_MIN <= len(c[3]) <= SUMMARY_MAX]
    if ok:
        return max(ok, key=lambda c: c[:3])[3]  # most sentences, richest variants, fewest filler
    fit = [c for c in cands if len(c[3]) <= SUMMARY_MAX]
    return max(fit, key=lambda c: (c[0], len(c[3])))[3] if fit else min(cands, key=lambda c: len(c[3]))[3]


def weekly_topic(m: dict) -> tuple[str, str]:
    rel = [f"{c[0]} {c[1]}" for c in _rows(m, "platform") + _rows(m, "components")]
    sec = _rows(m, "security")
    urgent = sum(1 for c in sec if c[0] in ("P0", "P1"))
    p0 = sum(1 for c in sec if c[0] == "P0")
    eos = sorted(_rows(m, "lifecycle"), key=lambda c: int(c[3][2:]) if c[3].startswith("D-") and c[3][2:].isdigit() else 9999)

    parts = []
    if p0:
        parts.append(f"실제 악용 취약점 {p0}건")
    elif urgent:
        parts.append(f"긴급 보안 권고 {urgent}건")
    if rel:
        parts.append(f"{rel[0]} 릴리스" + (f" 외 {len(rel) - 1}건" if len(rel) > 1 else ""))
    if eos:
        parts.append(f"{eos[0][0]} {eos[0][1]} 지원 종료 {eos[0][3]}")
    title = ""
    for p in parts:
        nxt = f"{title}, {p}" if title else p
        if len(nxt) <= TITLE_MAX:
            title = nxt
    title = title or "이번 주 인프라 변경 정리"

    if rel:
        s_rel = [f"이번 주 신규 릴리스는 {', '.join(rel[:k])}{f' 등 {len(rel)}건' if len(rel) > k else ''}입니다."
                 for k in (3, 2, 1) if k <= len(rel)]
        s_rel = list(dict.fromkeys(s_rel))
    else:
        s_rel = ["이번 주 승인된 신규 릴리스는 없습니다."]
    if sec and urgent:
        s_sec = [f"보안 권고 {len(sec)}건 중 긴급 {urgent}건을 먼저 확인하세요.", f"긴급 보안 권고 {urgent}건을 먼저 확인하세요."]
    elif sec:
        s_sec = [f"보안 권고 {len(sec)}건을 확인하세요."]
    else:
        s_sec = ["새로 승인된 주요 보안 권고는 없습니다."]
    s_eos = []
    if eos:
        word = f"{eos[0][0]} {eos[0][1]}"
        s_eos = [f"{word}{_josa(word, ('은', '는'))} {eos[0][2]}에 지원이 끝납니다.", f"{word} 지원 종료 {eos[0][3]}."]
    if urgent:  # urgent security leads, releases follow, EOS if room
        order, must = [s_sec, s_rel] + ([s_eos] if s_eos else []), 2
    else:
        order, must = [s_rel] + ([s_eos] if s_eos else []) + [s_sec], 1
    return title, _fit(order, must)


def security_summary(m: dict) -> str:
    rows = _rows(m, "evidence")
    if not rows:
        return ""
    prods = sorted({c[0] for c in _rows(m, "impact") if c and c[0] != "—"})
    first = rows[0]
    s = [f"{first[0]} 등 보안 권고 {len(rows)}건입니다." if len(rows) > 1 else f"{first[0]} 보안 권고입니다.",
         f"우선순위는 {first[1]}이며 영향 제품은 {', '.join(prods[:3])}입니다." if prods else f"우선순위는 {first[1]}입니다."]
    if any(c[3] == "예" for c in rows):
        s.append("실제 악용(CISA KEV)이 확인된 항목이 있습니다.")
    s.append("공식 권고의 패치 버전을 확인하고 적용 계획을 세우세요.")
    return " ".join(s)[:200]


def fill_topic(m: dict) -> dict:
    """Fill an empty topic block in place (never overwrites what a person wrote)."""
    topic = next((b for b in m["blocks"] if b["type"] == "topic"), None)
    if topic is None:
        return m
    if m["kind"] == "weekly":
        title, summary = weekly_topic(m)
        topic["title"] = topic.get("title") or title
        topic["summary"] = topic.get("summary") or summary
    elif not topic.get("summary"):
        topic["summary"] = security_summary(m)
    topic["auto"] = True  # shown as "자동 작성" until an editor saves their own wording
    return m
