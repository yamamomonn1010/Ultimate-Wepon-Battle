"""Flaskで2人分の入力を受け取り、対戦結果と実況を表示する。"""

from flask import Flask, render_template, request

from game.battle import Weapon, load_element_rules, resolve_battle
from game.commentary import PLAYERS, battle_commentary
from game.events import load_event_rules


app = Flask(__name__)
app.config["SHOW_BATTLE_POINTS"] = True
FIELDS = ("name", "element", "ability")


@app.route("/", methods=["GET", "POST"])
def arena():
    rules = load_element_rules()
    elements = sorted(rules.elements)
    entries = tuple(
        {field: request.form.get(f"{player}_{field}", "").replace("\r\n", "\n") for field in FIELDS}
        for player in PLAYERS
    )
    context = {"players": PLAYERS, "entries": entries, "elements": elements}
    if request.method == "GET":
        return render_template("arena.html", **context)

    errors = {}
    weapons = []
    for player, entry in zip(PLAYERS, entries):
        player_errors = []
        if entry["element"] not in rules.elements:
            player_errors.append("登録されている属性を選んでください。")
        try:
            weapons.append(Weapon(**entry))
        except ValueError as error:
            player_errors.append(str(error))
        if player_errors:
            errors[player] = player_errors

    if errors:
        return render_template("arena.html", errors=errors, **context), 400

    first, second = weapons
    events = load_event_rules()
    result = resolve_battle(first, second, rules, events=events)
    event = next((event for event in events if event.id == result.event_id), None)
    outcome = result.final_outcome
    verdict = "引き分け" if outcome == "引き分け" else f"{outcome}の勝利"
    return render_template(
        "result.html",
        commentary=battle_commentary(result, (first, second), event),
        show_battle_points=app.config["SHOW_BATTLE_POINTS"],
        verdict=verdict,
        **context,
    )
