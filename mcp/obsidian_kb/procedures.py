"""Tra quy trình trong 03-Policies: một cách tìm dùng chung cho trợ lý (search_notes) và luồng soạn tin cho khách (comm-radar gọi
POST /internal/procedures).

Người hỏi hiếm khi dùng đúng chữ trong tên quy trình, nên không bắt mọi từ phải khớp: mỗi quy trình được chấm theo số từ và cụm từ chung với
câu hỏi, từ càng ít quy trình có thì càng nặng, khớp ở tên thì nặng hơn. Chỉ là code, không gọi model nào. Bỏ quy trình `status: deprecated`.
Bên gọi tự xét đoạn trả về có trả lời được câu hỏi không: ở đây thà đưa dư một quy trình gần đúng còn hơn bỏ sót.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from .index import Index, fold
from .masking import Masker

FOLDER = "03-Policies"
HISTORY = "## Lịch sử thay đổi"
NOTES = 3
TOTAL = 5000                 # chữ trả về cho một câu hỏi
MIN_SCORE = 0.3              # phần câu hỏi mà quy trình phải có, tính theo sức nặng của từ
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_STOP = frozenset("la va cua cho co khong the nao gi duoc khi thi nhu o tai can phai lam cach mot cac nhung bao nhieu ve voi de toi anh chi em minh hay hoi "
                  "quy dinh trinh roi a nhe vay sao ban nay do dang se bi thu tuc khach hang".split())


def _terms(text: str) -> set[str]:
    """Từ và cặp từ liền nhau, bỏ dấu, bỏ từ quá chung. Cặp từ giữ cả từ chung ("mở tài khoản" khác "tài liệu mở")."""
    words = re.findall(r"\w+", fold(text))
    keep = [len(w) > 1 and w not in _STOP for w in words]
    return {w for w, ok in zip(words, keep, strict=True) if ok} | {f"{a} {b}" for a, b, x, y in zip(words, words[1:], keep, keep[1:], strict=False) if x or y}


def _body(row: Any) -> str:
    return _COMMENT.sub("", str(row["body"] or "")).split(HISTORY)[0].strip()


def rank(index: Index, asked: list[str], limit: int = NOTES) -> list[Any]:
    """Các quy trình còn hiệu lực sát câu hỏi nhất, sát trước. `asked`: câu hỏi, từ khoá."""
    want = {t for a in asked for t in _terms(a)}
    rows = [r for r in index.recent(FOLDER, None, 1000) if str(json.loads(r["fm"] or "{}").get("status") or "").strip().lower() != "deprecated"]
    if not want or not rows:
        return []
    read = [(r, _terms(f"{r['title']} {Path(r['path']).stem}"), _terms(_body(r))) for r in rows]
    seen = {t: sum(t in title or t in body for _, title, body in read) for t in want}
    weight = {t: math.log(1 + (len(rows) + 1) / (n or 1)) * (2 if " " in t else 1) for t, n in seen.items()}
    found = {t: w for t, w in weight.items() if seen[t]}      # chữ không quy trình nào có (tên riêng, lời dẫn) thì không tính vào mẫu số
    if not found:
        return []
    whole = max(sum(found.values()), sum(weight.values()) / 2)
    scored = [(sum(w * (1 if t in title else 0.6) for t, w in found.items() if t in title or t in body) / whole, r) for r, title, body in read]
    return [r for score, r in sorted(scored, key=lambda x: -x[0]) if score >= MIN_SCORE][:limit]


def _part(text: str, want: set[str], limit: int) -> str:
    """Ghi chú dài: giữ các đoạn sát câu hỏi, kèm đoạn ngay sau (các bước nối nhau) và tên mục chứa nó; đúng thứ tự trong ghi chú."""
    if len(text) <= limit:
        return text
    blocks = [b.strip() for b in re.split(r"\n\s*\n|\n(?=#{1,6}\s)", text) if b.strip()]
    head = [next((k for k in range(n, -1, -1) if blocks[k].startswith("#")), n) for n in range(len(blocks))]
    score = [len(want & _terms(b)) for b in blocks]
    chosen, used = set(), 0
    for n in sorted(range(len(blocks)), key=lambda n: (-score[n], n)):
        if not score[n] and chosen:
            break
        for k in (head[n], n, n + 1):
            if k < len(blocks) and k not in chosen and used + len(blocks[k]) + 2 <= limit:
                chosen.add(k)
                used += len(blocks[k]) + 2
    return "\n\n".join(blocks[k] for k in sorted(chosen)) or text[:limit].rsplit("\n", 1)[0]


def find(index: Index, m: Masker, asked: list[str], total: int = TOTAL) -> list[dict[str, str]]:
    """[{title, updated, text}] đã che tên và số; địa chỉ thì giữ (nơi làm thủ tục)."""
    index.refresh()
    want, out, left = {t for a in asked for t in _terms(a)}, [], total
    for r in rank(index, asked):
        fm = json.loads(r["fm"] or "{}")
        text = _part(m.mask(_body(r), address=False), want, left)          # che TOÀN VĂN rồi mới cắt
        if len(text) < 20:
            continue
        out.append({"title": m.mask(r["title"]), "updated": str(fm.get("updated") or fm.get("effective") or "")[:10], "text": text})
        left -= len(text)
        if left < 400:
            break
    return out
