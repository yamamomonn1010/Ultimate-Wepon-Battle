"""自由記述から、対戦判定に使う能力の特徴を読み取る。"""

from dataclasses import dataclass
import re
from typing import Literal
from unicodedata import normalize


AbilityStatus = Literal["分類済み", "未分類", "爆散対象"]
MainEffect = Literal["攻撃", "反射", "防御", "回復", "運操作", "力の蓄積", "反撃"]

ONE_USE = ("一度だけ", "1回だけ", "一回だけ")
CONDITION = re.compile(
    r"^(?P<condition>一度だけ|(?:[0-9]+|[一二三四五六七八九十]+)回だけ"
    r"|[^、,。!?]+?(?:とき(?:だけ)?|時(?:だけ)?|場合(?:だけ)?|なら|れば))"
    r"[、,]?\s*"
)
COST = re.compile(
    r"(?:代わりに|かわりに|代償として|が[、,](?=自分にも|外すと|自身にも))"
    r"[、,]?\s*(?P<cost>.+)$"
)

# 文全体が明確な保証に当てはまるときだけ爆散させる。
ABSOLUTE_EFFECT = re.compile(
    r"(?:何があっても(?:必ず勝つ|負けない)|(?:必ず|絶対に)勝つ"
    r"|(?:すべて|全て)の攻撃を無効化(?:する|して(?:必ず|絶対に)勝つ)"
    r"|どんな攻撃も無効化する|(?:常に|永久に)無敵(?:になる|である))"
    r"(?:武器|剣)?"
)
DAMAGE_COUNTER = re.compile(
    r"ピンチになるまで攻撃できないが[、,]\s*"
    r"(?:相手の)?攻撃を受けるほど力を蓄え[、,]\s*(?:強力な)?反撃を放つ"
)
EFFECT_PATTERNS: tuple[tuple[MainEffect, tuple[str, ...], str], ...] = (
    ("攻撃", ("直接攻撃",), r"(?:相手に)?体当たりする|(?:相手を)?直接攻撃する"),
    ("攻撃", ("間接攻撃", "影から攻撃"), r"影の中から(?:攻撃する|の攻撃が可能)"),
    ("攻撃", ("直接攻撃", "連続攻撃"), r"(?:軽い)?斬撃を(?:高速で)?何度も繰り返す|連続で斬撃を放つ"),
    ("攻撃", ("直接攻撃", "高威力の単発攻撃"), r"(?:超)?高威力の斬撃を一度放つ"),
    ("攻撃", ("直接攻撃", "高威力の斬撃"), r"(?:超)?高威力の斬撃を放つ"),
    ("反射", (), r"(?:(?:相手|敵)(?:から)?の)?攻撃を(?:反射(?:する|できる|することができる)|跳ね返(?:す|せる|すことができる))"),
    ("防御", (), r"無敵になる|(?:相手の)?攻撃を防ぐ"),
    ("回復", (), r"(?:自分の)?体力を回復する"),
    ("運操作", (), r"(?:自分の)?運を(?:上げる|操作する)"),
)


@dataclass(frozen=True)
class AbilityAnalysis:
    status: AbilityStatus
    main_effect: MainEffect | None
    tags: tuple[str, ...]
    condition: str | None
    cost: str | None
    reason: str
    effects: tuple[MainEffect, ...] = ()
    triggers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def has_effect(self, effect: MainEffect) -> bool:
        return self.status == "分類済み" and (effect == self.main_effect or effect in self.effects)


def analyze_ability(description: str) -> AbilityAnalysis:
    """文節全体が対応する形に限って特徴を抽出する。"""
    text = normalize("NFKC", description).strip().rstrip("。.!?").strip()
    if DAMAGE_COUNTER.fullmatch(text):
        return AbilityAnalysis(
            "分類済み", "力の蓄積", ("被弾で蓄積",), "ピンチ時・被弾で蓄積", None,
            "被弾で力を蓄え、ピンチで反撃する能力として認識した。",
            effects=("力の蓄積", "反撃"), triggers=("ピンチ", "被弾"), limitations=("発動前は攻撃不可",),
        )

    condition_match = CONDITION.match(text)
    condition = condition_match["condition"] if condition_match else None
    effect_text = text[condition_match.end():] if condition_match else text
    cost_match = COST.search(effect_text)
    cost = cost_match["cost"] if cost_match else None
    if cost_match:
        effect_text = effect_text[:cost_match.start()].rstrip(" 、,")

    context = ""
    if condition:
        context += f" 発動条件「{condition}」。"
    if cost:
        context += f" 代償「{cost}」。"
    if condition is None and cost is None and ABSOLUTE_EFFECT.fullmatch(text):
        return AbilityAnalysis(
            "爆散対象", None, (), None, None,
            "無条件の勝利や全面無効化を保証するため、持ち主が爆散する。",
        )

    # 「さらに」「同時に」で明示された効果だけを独立した効果として扱う。
    parts = re.split(r"([、,。.!?]\s*(?:さらに|同時に)?\s*)", effect_text)
    clauses, separators = parts[::2], parts[1::2]
    effects: list[MainEffect] = []
    tags: list[str] = []
    for clause in clauses:
        for effect, features, pattern in EFFECT_PATTERNS:
            if re.fullmatch(pattern, clause.strip()):
                effects.append(effect)
                tags.extend(features)
                break
        else:
            return AbilityAnalysis(
                "未分類", None, (), condition, cost,
                "主効果を特定できないため、自由枠の基本点を適用する。" + context,
            )

    effects_tuple = tuple(dict.fromkeys(effects))
    if len(effects_tuple) > 1 and any(
        not separator.rstrip().endswith(("さらに", "同時に")) for separator in separators
    ):
        return AbilityAnalysis(
            "未分類", None, (), condition, cost,
            "効果の関係が定まらないため、自由枠の基本点を適用する。" + context,
        )
    if condition in ONE_USE and "高威力の斬撃" in tags:
        tags.append("高威力の単発攻撃")
    tags_tuple = tuple(dict.fromkeys(tags))
    return AbilityAnalysis(
        "分類済み", effects_tuple[0], tags_tuple, condition, cost,
        f"効果を「{'・'.join(effects_tuple)}」として認識した。" + context,
        effects=effects_tuple,
    )
