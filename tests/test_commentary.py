"""対戦結果から作る実況と累積ポイントを検証する。"""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from game.battle import Weapon, load_element_rules, resolve_battle
from game.commentary import battle_commentary, load_commentary
from game.events import load_event_rules


class CommentaryTests(TestCase):
    def setUp(self) -> None:
        self.rules = load_element_rules()
        self.events = load_event_rules()
        self.templates = load_commentary()
        self.recovery = Weapon("左", "水", "自分の体力を回復する")

    def assert_variant(self, line, category, **values):
        self.assertIn(line.text, [text.format(**values) for text in self.templates[category]])

    def test_opening_and_luck_steps_explain_a_draw_with_actual_totals(self) -> None:
        weapons = (
            Weapon("炎刀", "炎", "自分の運を上げる"),
            Weapon("やかん", "水", self.recovery.ability),
        )
        result = resolve_battle(*weapons, self.rules, seed=2, events=())
        lines = battle_commentary(result, weapons)

        self.assertEqual([line.points for line in lines], [(1, 1), (1, 3), (2, 3), (3, 4), (4, 4), (4, 4), (4, 4)])
        self.assert_variant(lines[1], "attribute_advantage", player="2P", element="水", opponent_element="炎")
        self.assert_variant(lines[2], "ability_luck", player="1P")
        self.assert_variant(lines[3], "weapon_luck", player="両者")
        self.assert_variant(lines[4], "match_luck", player="1P")
        self.assert_variant(lines[5], "caught_up", player="1P", cause="運")
        self.assert_variant(lines[6], "draw")
        self.assertEqual(lines, battle_commentary(result, weapons))
        self.assertEqual(result, resolve_battle(*weapons, self.rules, seed=2, events=()))

    def test_comeback_win_and_close_loss_are_distinct(self) -> None:
        # 同属性で反射側に先行点。直接攻撃側は三種類の運のうち二つで逆転できる。
        weapons = (Weapon("ひっくり返しの鏡", "水", "相手の攻撃を反射する"), Weapon("炎刀", "水", "相手に体当たりする"))
        for seed, verdict in ((0, "引き分け"), (1, "2P")):
            with self.subTest(seed=seed):
                result = resolve_battle(*weapons, self.rules, seed=seed, events=())
                lines = battle_commentary(result, weapons)
                self.assertEqual(result.final_outcome, verdict)
                self.assert_variant(lines[2], "ability_matchup", player="1P")
                self.assert_variant(
                    lines[-2], "caught_up" if verdict == "引き分け" else "comeback", player="2P", cause="運"
                )
        other = (Weapon("炎刀", "炎", "自分の運を上げる"), Weapon("やかん", "水", self.recovery.ability))
        result = resolve_battle(*other, self.rules, seed=0, events=())
        self.assertEqual(result.final_outcome, "2P")
        self.assert_variant(battle_commentary(result, other)[-2], "close")

    def test_event_line_applies_only_actual_adjustment(self) -> None:
        for seed, first, second in (
            (77, self.recovery, replace(self.recovery, element="炎")),
            (149, replace(self.recovery, ability="自分の運を上げる"), self.recovery),
            (795, self.recovery, replace(self.recovery, element="炎")),
        ):
            with self.subTest(seed=seed):
                weapons = (first, second)
                result = resolve_battle(*weapons, self.rules, seed=seed, events=self.events)
                event = next(event for event in self.events if event.id == result.event_id)
                lines = battle_commentary(result, weapons, event)
                index = next(i for i, line in enumerate(lines) if event.message in line.text)
                ordinary = tuple(score.total for score in result.scores)
                final = tuple(score.total for score in (result.adjusted_scores or result.scores))
                self.assertEqual(lines[index - 1].points, ordinary)
                self.assertEqual(lines[index].points, final)
                self.assertEqual(lines[-1].points, final)
                if event.effect == "force_draw":
                    self.assert_variant(lines[index], "event_draw", event=event.message)
                    self.assert_variant(lines[-1], "draw")

    def test_negative_luck_is_accounted_for_at_the_penalty_line(self) -> None:
        weapons = (self.recovery, self.recovery)
        result = resolve_battle(*weapons, self.rules, seed=0, events=())
        first, second = result.scores
        # 現行の配点はそのままに、将来の減点を表示データだけで検証する。
        result = replace(
            result, scores=(replace(first, weapon_luck_points=1), replace(second, weapon_luck_points=-1)),
            provisional_outcome="1P", final_outcome="1P",
        )
        lines = battle_commentary(result, weapons)
        self.assert_variant(lines[2], "penalty", player="2P", factor="武器固有の運")
        self.assertEqual(lines[2].points, (1, 0))
        self.assert_variant(lines[3], "weapon_luck", player="1P")
        self.assertEqual(lines[3].points, (2, 0))
        self.assertEqual(lines[-1].points, (2, 0))

    def test_explosion_has_no_normal_lines_or_points(self) -> None:
        explosive = replace(self.recovery, ability="何があっても必ず勝つ")
        weapons = (explosive, self.recovery)
        result = resolve_battle(*weapons, self.rules)
        lines = battle_commentary(result, weapons)
        self.assertIsNone(result.scores)
        self.assertEqual(len(lines), 3)
        self.assertTrue(all(line.points is None for line in lines))
        self.assert_variant(lines[1], "explosion", player="1P", weapon=explosive.name)
        self.assert_variant(lines[2], "victory", player="2P", weapon=self.recovery.name)

    def test_invalid_category_and_templates_are_rejected(self) -> None:
        for changes in (
            {"unexpected": ["未定義"]},
            {"opening": []},
            {"opening": [42]},
            {"opening": [" "]},
            {"opening": ["{unknown}"]},
            {"opening": ["{"]},
            {"victory": ["勝利！"]},
            {"victory": ["{player.__class__}の勝利！"]},
        ):
            with self.subTest(changes=changes), TemporaryDirectory() as directory:
                path = Path(directory) / "commentary.json"
                path.write_text(json.dumps({**self.templates, **changes}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_commentary(path)
