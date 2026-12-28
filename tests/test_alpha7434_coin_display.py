"""Alpha 7.4.34: кошелёк показывается всеми тремя номиналами, а не только золотом.

Раньше в листе игрока стояла строка «💰 15 зм», и серебро с медью из кошелька не
появлялись ни в листе, ни в результате хода, когда менялось одно золото.
"""
import unittest

from engine import turns
from engine.economy import wallet_text


def purse(gold=0, silver=0, copper=0):
    return {"gold": gold, "silver": silver, "copper": copper}


class WalletTextTest(unittest.TestCase):
    def test_all_three_denominations_in_fixed_order(self):
        self.assertEqual(wallet_text(purse(15, 3, 40)), "15 зм · 3 см · 40 мм")

    def test_zero_denominations_are_shown_explicitly(self):
        self.assertEqual(wallet_text(purse(copper=7)), "0 зм · 0 см · 7 мм")

    def test_empty_state_renders_zeros(self):
        self.assertEqual(wallet_text({}), "0 зм · 0 см · 0 мм")

    def test_broken_values_do_not_hide_other_coins(self):
        self.assertEqual(wallet_text({"gold": "много", "silver": -3, "copper": 12}),
                         "0 зм · 0 см · 12 мм")


class CoinDetailsTest(unittest.TestCase):
    def test_gold_only_change_still_shows_silver_and_copper(self):
        lines = turns.coin_details(purse(4, 5, 5), purse(10, 5, 5))
        self.assertEqual(lines, ["Золото 4 → 10 зм", "Кошелёк: 10 зм · 5 см · 5 мм"])

    def test_silver_change_reports_full_purse(self):
        lines = turns.coin_details(purse(4, 5, 5), purse(4, 2, 5))
        self.assertEqual(lines, ["Серебро 5 → 2 см", "Кошелёк: 4 зм · 2 см · 5 мм"])

    def test_copper_change_reports_full_purse(self):
        lines = turns.coin_details(purse(4, 5, 5), purse(4, 5, 0))
        self.assertEqual(lines, ["Медь 5 → 0 мм", "Кошелёк: 4 зм · 5 см · 0 мм"])

    def test_untouched_wallet_says_nothing(self):
        self.assertEqual(turns.coin_details(purse(4, 5, 5), purse(4, 5, 5)), [])

    def test_missing_coins_compare_as_zero(self):
        self.assertEqual(turns.coin_details({}, purse(silver=6)),
                         ["Серебро 0 → 6 см", "Кошелёк: 0 зм · 6 см · 0 мм"])


class SheetTemplateTest(unittest.TestCase):
    def test_sheet_template_has_all_three_coins(self):
        self.assertIn("💰 15 зм · 3 см · 40 мм", turns.CHARACTER_CREATION_RULES)

    def test_rule_forbids_collapsing_coins_into_gold(self):
        rules = turns.CHARACTER_CREATION_RULES
        self.assertIn("КОШЕЛЁК ВСЕГДА ТРЕМЯ НОМИНАЛАМИ", rules)
        self.assertIn("Не сворачивай серебро и медь в золото", rules)


class WalletCommandTest(unittest.TestCase):
    def test_wallet_command_prints_every_denomination(self):
        state = {"hp": 10, "max_hp": 10, **purse(9, 4, 2)}
        updated, text = turns._engine_command(state, "/wallet", {})
        self.assertEqual(updated["gold"], 9)
        self.assertEqual(text, "Кошелёк: 9 зм · 4 см · 2 мм.")


if __name__ == "__main__":
    unittest.main()
