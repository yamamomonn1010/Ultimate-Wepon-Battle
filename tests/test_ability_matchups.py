"""第5段階の能力解析・相性・実況を検証する。"""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app import app
from game.abilities import analyze_ability
from game.battle import Weapon, load_element_rules, resolve_battle
from game.commentary import battle_commentary
from game.events import load_event_rules
from game.matchups import load_matchup_points


COUNTER = "ピンチになるまで攻撃できないが、相手の攻撃を受けるほど力を蓄え、強力な反撃を放つ。"
REPEATED = "軽い斬撃を高速で何度も繰り返す。"
HEAVY = "一度だけ超高威力の斬撃を放つが、外すと大きな隙ができる。"
RECOVERY = "自分の体力を回復する"
REFLECT = "相手の攻撃を反射する"


class AbilityMatchupTests(TestCase):
    def setUp(self) -> None:
        self.rules = load_element_rules()
        self.counter = Weapon("輝刀丸", "風", COUNTER)

    def test_rephrasing_and_guarded_reflection(self) -> None:
        self.assertEqual(analyze_ability("影の中から攻撃する"), analyze_ability("影の中からの攻撃が可能"))
        plain = analyze_ability(REFLECT)
        for text in ("敵からの攻撃を跳ね返す", "相手の攻撃を跳ね返すことができる"):
            self.assertEqual(analyze_ability(text), plain)
        for text in ("相手の攻撃を反射できない", "自分の攻撃を反射する", "敵からの攻撃を跳ね返せない"):
            self.assertEqual(analyze_ability(text).status, "未分類")
        self.assertEqual(analyze_ability(f"一度だけ{REFLECT}").condition, "一度だけ")
        self.assertEqual(analyze_ability(f"ピンチの時だけ{REFLECT}").condition, "ピンチの時だけ")
        self.assertEqual(analyze_ability(f"{REFLECT}が、自分にもダメージが入る").cost, "自分にもダメージが入る")

    def test_multiple_effects_and_counter_profile(self) -> None:
        combined = analyze_ability(f"{REFLECT}、さらに自分の運を上げる")
        self.assertEqual(combined.main_effect, "反射")
        self.assertEqual(combined.effects, ("反射", "運操作"))
        self.assertEqual(analyze_ability(f"{REFLECT}、さらに月曜日を変える").status, "未分類")
        counter = analyze_ability(COUNTER)
        self.assertEqual(counter.effects, ("力の蓄積", "反撃"))
        self.assertEqual(counter.triggers, ("ピンチ", "被弾"))
        self.assertEqual(counter.limitations, ("発動前は攻撃不可",))
        heavy = analyze_ability(HEAVY)
        self.assertIn("高威力の単発攻撃", heavy.tags)
        self.assertEqual(heavy.cost, "外すと大きな隙ができる")
        self.assertNotIn("高威力の単発攻撃", analyze_ability("高威力の斬撃を放つ").tags)

    def test_counter_depends_on_opponents_and_is_symmetric(self) -> None:
        for description, points, category in (
            (REPEATED, 1, "counter_repeated"),
            (HEAVY, -1, "counter_heavy"),
            (RECOVERY, 0, "counter_passive"),
            ("影の中から攻撃する", 0, None),
            ("相手の月曜日を火曜日にする", 0, None),
        ):
            opponent = Weapon("相手", "風", description)
            for index, weapons in enumerate(((self.counter, opponent), (opponent, self.counter))):
                with self.subTest(description=description, index=index):
                    result = resolve_battle(*weapons, self.rules, seed=42, events=())
                    self.assertEqual(result.scores[index].ability_matchup_points, points)
                    self.assertEqual(result.scores[1 - index].ability_matchup_points, 0)
                    matchup = result.ability_matchups[index]
                    self.assertEqual(matchup.category if matchup else None, category)
                    self.assertEqual(result, resolve_battle(*weapons, self.rules, seed=42, events=()))

        renamed = replace(self.counter, name="別名")
        opponent = Weapon("相手", "風", REPEATED)
        result = resolve_battle(renamed, opponent, self.rules, seed=0, events=())
        self.assertEqual(result.scores[0].ability_matchup_points, 1)

    def test_conditions_and_costs_do_not_grant_unconditional_reflection(self) -> None:
        repeated = Weapon("連刃", "水", REPEATED)
        heavy = Weapon("一撃", "水", HEAVY)
        for text, against_repeated, against_heavy in (
            (REFLECT, 1, 1),
            (f"一度だけ{REFLECT}", 0, 1),
            (f"ピンチの時だけ{REFLECT}", 0, 0),
            (f"{REFLECT}が、自分にもダメージが入る", 0, 0),
        ):
            for opponent, points in ((repeated, against_repeated), (heavy, against_heavy)):
                with self.subTest(text=text, opponent=opponent):
                    result = resolve_battle(Weapon("鏡", "水", text), opponent, self.rules, seed=2, events=())
                    self.assertEqual(result.scores[0].ability_matchup_points, points)

    def test_commentary_applies_each_matchup_once_and_events_use_the_final_scores(self) -> None:
        events = load_event_rules()
        for description, points, phrase in ((REPEATED, 2, "好相性"), (HEAVY, 0, "力を蓄えにくい相性")):
            weapons = (self.counter, Weapon("相手", "風", description))
            for seed in (0, 149, 795):
                with self.subTest(description=description, seed=seed):
                    result = resolve_battle(*weapons, self.rules, seed=seed, events=events)
                    event = next((event for event in events if event.id == result.event_id), None)
                    lines = battle_commentary(result, weapons, event)
                    self.assertEqual(lines[0].points, (1, 1))
                    self.assertEqual(lines[2].points, (points, 1))
                    self.assertIn(phrase, lines[2].text)
                    self.assertEqual(sum(phrase in line.text for line in lines), 1)
                    self.assertEqual(lines[-1].points, tuple(score.total for score in (result.adjusted_scores or result.scores)))

    def test_disabled_and_invalid_points_settings(self) -> None:
        points = load_matchup_points()
        opponent = Weapon("相手", "風", REPEATED)
        with patch("game.battle.load_matchup_points", return_value={**points, "counter_repeated": 0}):
            result = resolve_battle(self.counter, opponent, self.rules, seed=0, events=())
        self.assertEqual(result.scores[0].ability_matchup_points, 0)
        self.assertIsNone(result.ability_matchups[0])

        with TemporaryDirectory() as directory:
            path = Path(directory) / "ability_matchups.json"
            for invalid in (True, 3, -1):
                path.write_text(json.dumps({**points, "counter_repeated": invalid}), encoding="utf-8")
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    load_matchup_points(path)

    def test_web_narrates_the_matchup_with_or_without_points(self) -> None:
        inputs = {
            "1P_name": self.counter.name, "1P_element": "風", "1P_ability": COUNTER,
            "2P_name": "連刃・千ノ啼", "2P_element": "風", "2P_ability": REPEATED,
        }
        for enabled in (True, False):
            with self.subTest(enabled=enabled), patch.dict(app.config, SHOW_BATTLE_POINTS=enabled):
                response = app.test_client().post("/", data=inputs)
                self.assertEqual(response.status_code, 200)
                text = response.get_data(as_text=True)
                self.assertIn("1Pの蓄積型能力にとって好相性", text)
                self.assertEqual("（1P:2 point 2P:1 point）" in text, enabled)
