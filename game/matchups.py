"""両者の能力の特徴から、通常得点に使う相性を評価する。"""

from dataclasses import dataclass
import json
from pathlib import Path

from game.abilities import ONE_USE, AbilityAnalysis


MATCHUPS_PATH = Path(__file__).resolve().parents[1] / "data" / "ability_matchups.json"
POINT_RANGES = {
    "ability_matchup": range(0, 3),
    "counter_repeated": range(0, 3),
    "counter_heavy": range(-2, 1),
}


@dataclass(frozen=True)
class AbilityMatchup:
    category: str
    points: int
    reason: str


def load_matchup_points(path: Path = MATCHUPS_PATH) -> dict[str, int]:
    points = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(points, dict) or points.keys() != POINT_RANGES.keys():
        raise ValueError("能力相性の設定項目が定義と一致しません。")
    for category, value in points.items():
        if type(value) is not int or value not in POINT_RANGES[category]:
            raise ValueError(f"能力相性「{category}」の点数が範囲外です。")
    return points


def evaluate_ability_matchup(
    ability: AbilityAnalysis, opponent: AbilityAnalysis, points: dict[str, int],
) -> AbilityMatchup | None:
    if ability.status != "分類済み" or opponent.status != "分類済み":
        return None

    repeated = "連続攻撃" in opponent.tags
    heavy = "高威力の単発攻撃" in opponent.tags
    opponent_can_use_attack = opponent.condition is None or (heavy and opponent.condition in ONE_USE)

    if ability.has_effect("反射") and "直接攻撃" in opponent.tags and opponent_can_use_attack:
        # 一度だけの反射には、相手も単発と明示された場合だけ相性点を付ける。
        can_reflect = ability.condition is None or (ability.condition in ONE_USE and heavy and not repeated)
        if not can_reflect or ability.cost is not None:
            return AbilityMatchup("reflection_limited", 0, "反射の発動条件または代償を評価できず、相性補正なし。")
        if points["ability_matchup"]:
            return AbilityMatchup("ability_matchup", points["ability_matchup"], "相手の直接攻撃を反射する相性が有利。")

    if (
        ability.has_effect("力の蓄積")
        and ability.has_effect("反撃")
        and all(trigger in ability.triggers for trigger in ("ピンチ", "被弾"))
        and "発動前は攻撃不可" in ability.limitations
    ):
        if not opponent.has_effect("攻撃") and not opponent.has_effect("反撃"):
            return AbilityMatchup("counter_passive", 0, "相手に攻撃の特徴がなく、被弾で蓄積する能力に相性補正なし。")
        if opponent_can_use_attack and repeated != heavy:
            if repeated and points["counter_repeated"]:
                return AbilityMatchup("counter_repeated", points["counter_repeated"], "連続攻撃に対して被弾蓄積が有利。")
            if heavy and points["counter_heavy"]:
                return AbilityMatchup("counter_heavy", points["counter_heavy"], "高威力の単発攻撃には蓄積の条件が不利。")

    return None
