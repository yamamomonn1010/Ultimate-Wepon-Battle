"""確定済みの対戦結果を、実況文と累積ポイントに変換する。"""

from dataclasses import dataclass
import json
from pathlib import Path
from random import Random
from string import Formatter

from game.battle import BattleResult, Weapon, outcome_from_points
from game.events import EventRule


COMMENTARY_PATH = Path(__file__).resolve().parents[1] / "data" / "commentary.json"
PLAYERS = ("1P", "2P")
FIELDS = {
    "opening": set(),
    "attribute_advantage": {"player", "element", "opponent_element"},
    "attribute_even": set(),
    "ability_matchup": {"player"},
    "reflection_limited": {"player"},
    "counter_repeated": {"player"},
    "counter_heavy": {"player"},
    "counter_passive": {"player"},
    "ability_luck": {"player"},
    "weapon_luck": {"player"},
    "match_luck": {"player"},
    "penalty": {"player", "factor"},
    "close": set(),
    "comeback": {"player", "cause"},
    "caught_up": {"player", "cause"},
    "event_draw": {"event"},
    "explosion": {"player", "weapon"},
    "victory": {"player", "weapon"},
    "draw": set(),
}
LUCK_STAGES = (
    ("ability_luck", "能力による運"),
    ("weapon_luck", "武器固有の運"),
    ("match_luck", "試合ごとの運"),
)


@dataclass(frozen=True)
class CommentaryLine:
    text: str
    points: tuple[int, int] | None


def load_commentary(path: Path = COMMENTARY_PATH) -> dict[str, list[str]]:
    """カテゴリーと、各カテゴリーで使える名前付きプレースホルダーを検証する。"""
    templates = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(templates, dict) or templates.keys() != FIELDS.keys():
        raise ValueError("実況のカテゴリーが定義と一致しません。")

    formatter = Formatter()
    for category, variants in templates.items():
        if not isinstance(variants, list) or not variants:
            raise ValueError(f"実況「{category}」には定型文の一覧が必要です。")
        for variant in variants:
            if not isinstance(variant, str) or not variant.strip():
                raise ValueError(f"実況「{category}」に空または無効な定型文があります。")
            try:
                used_fields = set()
                for _, field, format_spec, conversion in formatter.parse(variant):
                    if field is None:
                        continue
                    if field not in FIELDS[category] or format_spec or conversion:
                        raise ValueError(f"無効なプレースホルダー: {field}")
                    used_fields.add(field)
                if FIELDS[category] - {"weapon"} - used_fields:
                    raise ValueError("必要なプレースホルダーがありません。")
            except ValueError as error:
                raise ValueError(f"実況「{category}」の定型文が無効です: {error}") from error
    return templates


def battle_commentary(
    result: BattleResult,
    weapons: tuple[Weapon, Weapon],
    event: EventRule | None = None,
) -> list[CommentaryLine]:
    """各項目を実況の順に積み上げる。表示用の乱数はここだけで使う。"""
    templates = load_commentary()
    seed = result.seed if result.seed is not None else repr(weapons)
    random = Random(f"{seed}:commentary")
    lines: list[CommentaryLine] = []
    points = [score.ability_base_points for score in result.scores] if result.scores is not None else None

    def add_text(text: str) -> None:
        snapshot = (points[0], points[1]) if points is not None else None
        lines.append(CommentaryLine(text, snapshot))

    def add(category: str, **values: str) -> None:
        add_text(random.choice(templates[category]).format(**values))

    add("opening")
    if result.scores is None:
        for player, weapon, ability in zip(PLAYERS, weapons, result.ability_analyses):
            if ability.status == "爆散対象":
                add("explosion", player=player, weapon=weapon.name)
    else:
        assert points is not None
        if not any(score.attribute_points for score in result.scores):
            add("attribute_even")
        for index, score in enumerate(result.scores):
            points[index] += score.attribute_points
            if score.attribute_points > 0:
                add("attribute_advantage", player=PLAYERS[index],
                    element=weapons[index].element, opponent_element=weapons[1 - index].element)
            elif score.attribute_points < 0:
                add("penalty", player=PLAYERS[index], factor="属性相性")

        for index, (score, matchup) in enumerate(zip(result.scores, result.ability_matchups)):
            points[index] += score.ability_matchup_points
            if matchup is not None:
                add(matchup.category, player=PLAYERS[index])
        before_luck = outcome_from_points(*points)

        for category, factor in LUCK_STAGES:
            deltas = [getattr(score, f"{category}_points") for score in result.scores]
            for index, delta in enumerate(deltas):
                if delta < 0:
                    points[index] += delta
                    add("penalty", player=PLAYERS[index], factor=factor)
            boosted = []
            for index, delta in enumerate(deltas):
                if delta > 0:
                    points[index] += delta
                    boosted.append(PLAYERS[index])
            if boosted:
                add(category, player=boosted[0] if len(boosted) == 1 else "両者")

        if event is not None:
            if result.adjusted_scores is not None:
                points[:] = [score.total for score in result.adjusted_scores]
            if event.effect == "force_draw":
                add("event_draw", event=event.message)
            else:
                add_text(event.message)

        final = result.final_outcome
        event_changed_outcome = final != result.provisional_outcome
        previous = result.provisional_outcome if event_changed_outcome else before_luck
        cause = "特殊イベント" if event_changed_outcome else "運"
        if final != previous and previous in PLAYERS and (event is None or event.effect != "force_draw"):
            if final == "引き分け":
                add("caught_up", player=PLAYERS[1 - PLAYERS.index(previous)], cause=cause)
            else:
                add("comeback", player=final, cause=cause)
        elif abs(points[0] - points[1]) == 1 and final in PLAYERS:
            add("close")

    if result.final_outcome == "引き分け":
        add("draw")
    else:
        winner = result.final_outcome
        add("victory", player=winner, weapon=weapons[PLAYERS.index(winner)].name)
    return lines
