"""按实际抽取顺序计算间隔，再按卡池筛选。加急招募与赠礼均不影响保底。"""

from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from .gacha import filter_rows, order, pool_key, pool_name
from .localization import HAN


@dataclass
class Hit:
    item: dict
    position: int
    gap: int
    up: bool | None


@dataclass
class Pool:
    kind: str
    name: str
    pid: str
    up: dict
    tab: str
    latest: int = 0
    paid: int = 0
    unknown: int = 0
    free: list = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    tail: int = 0
    current: bool = False
    shared_unknown: bool = False

    @property
    def weapon(self):
        return self.kind == "Weapon"

    @property
    def total(self):
        return self.paid + self.unknown + len(self.free)

    def featured(self, row):
        if not self.up:
            return None
        if row.get("item_id") in self.up or row["item_name"] in self.up.values():
            return True
        # 没有可对照的编号或中文名称时，不能将未知结果标为抽歪。
        prefix = "wpn_" if self.weapon else "chr_"
        if row.get("item_id", "").startswith(prefix) or (
            HAN.search(row["item_name"]) and all(self.up.values())
        ):
            return False
        return None

    def progress(self):
        """只对最近特许及限时武器展示估计。缺失免费标记时不给出假精度。"""
        if not self.current:
            return []
        first = next((hit for hit in self.hits if hit.up), None)
        uncertain = not self.up or any(hit.up is None for hit in self.hits)
        if self.weapon:
            if "constant" in self.pid or self.pid.startswith("rerun_"):
                return []
            if self.total % 10:
                return [
                    ("距小保底", "待补齐", "申领记录不足整十件"),
                    ("距大保底", "—", "按完整十连计算"),
                ]
            batches = self.total // 10
            since = self.tail // 10
            small = (
                (f"{4 - since} 次十连", f"进度 {since}/4") if since < 4 else ("—", "记录可能不完整")
            )
            if first:
                large = ("已触发", f"第 {first.position} 抽获得提升武器")
            elif not uncertain and batches < 8:
                large = (f"{8 - batches} 次十连", f"进度 {batches}/8")
            else:
                large = ("—", "提升武器或记录待确认")
            return [("距小保底", *small), ("距大保底", *large)]
        if self.kind != "Special":
            return []
        if self.shared_unknown or self.tail >= 80:
            small = ("—", "免费标记或记录不全")
        else:
            small = (f"{80 - self.tail} 抽", f"进度 {self.tail}/80")
        if self.unknown:
            large = token = ("—", "缺少免费标记")
        else:
            if first:
                large = ("已消耗", f"第 {first.position} 抽获得{first.item['item_name']}")
            elif not uncertain and self.paid < 120:
                large = (f"{120 - self.paid} 抽", f"进度 {self.paid}/120")
            else:
                large = ("—", "提升干员或记录待确认")
            token = (f"{240 - self.paid % 240} 抽", f"进度 {self.paid % 240}/240")
        return [("距小保底", *small), ("距大保底", *large), ("距下次信物", *token)]


def pools(rows, rules, query=""):
    """特许池跨期继承六星间隔，重构独立继承，武器和其他池按池计算。"""
    groups = OrderedDict()
    gaps = Counter()
    missing = set()
    for row in sorted(rows, key=order):
        if row["kind"] != "draw":
            continue
        key = pool_key(row)
        kind, pid, version = key
        if key not in groups:
            name, up, tab = rules.get(pid, ("", {}, ""))
            label = name or pool_name(row)
            if version:
                label += f" · 第{version}期"
            groups[key] = Pool(kind, label, pid, up, tab)
        pool = groups[key]
        groups.move_to_end(key)
        pool.latest = row["gacha_ts"]
        series = kind if kind in ("Special", "Rerun") else key
        if row.get("is_free"):
            pool.free.append(row)
        else:
            if not pool.weapon and "is_free" not in row:
                pool.unknown += 1
                missing.add(series)
            else:
                pool.paid += 1
            gaps[series] += 1
            if row["rarity"] == 6:
                pool.hits.append(
                    Hit(row, pool.paid + pool.unknown, gaps[series], pool.featured(row))
                )
                gaps[series] = 0
                missing.discard(series)
        pool.shared_unknown = series in missing
        pool.tail = gaps[series]
    # 最新指该角色最近有抽取记录的池，不根据系统时间猜测开放状态。
    recent = list(reversed(groups.items()))
    for kind in ("Special", "Weapon"):
        current = next((p for _, p in recent if p.kind == kind), None)
        if current:
            current.current = True
    visible = filter_rows(rows, query, names={key: p.name for key, p in recent})
    selected = {pool_key(row) for row in visible}
    return [p for key, p in recent if key in selected], visible


def totals(groups):
    counted = [p for p in groups if p.total]
    hits = [h for p in counted for h in p.hits]
    free_six = [r for p in counted for r in p.free if r["rarity"] == 6]
    up = [h.up for h in hits] + [p.featured(r) for p in counted for r in p.free if r["rarity"] == 6]
    return {
        "total": sum(p.total for p in counted),
        "paid": sum(p.paid for p in counted),
        "free": sum(len(p.free) for p in counted),
        "unknown": sum(p.unknown for p in counted),
        "six": len(hits) + len(free_six),
        "up": None if None in up else sum(up),
    }
