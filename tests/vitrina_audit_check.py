"""Regression checks for the production reconciliation findings."""
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from avtootchet.marketing.export import Directions
from avtootchet.vitrina import collect as C, metrics as M, people as P


class ReconciliationChecks(unittest.TestCase):
    def test_order_header_uses_same_scope_as_orders(self):
        q, cols = C.q_order_head({"kind": "ВидЗН", "payer": "Плательщик", "contract": "Договор"})
        self.assertIn(C._order_scope("З"), q)
        self.assertEqual(cols, ("Номер", "Вид", "Плательщик", "Договор"))

    def test_order_header_error_cleared_only_when_orders_refreshed(self):
        title = "Вид, плательщик, договор ЗН"
        old_meta = {"errors": {title: "old error"}}
        meta = {"errors": {}, "collected_at": "2026-12-02 19:00", "to": "2026-12-02", "cutoffs": {}}
        self.assertIn(title, C.merge_light({}, old_meta, {}, meta)[1]["errors"])
        self.assertNotIn(title, C.merge_light({}, old_meta, {"orders": []}, meta)[1]["errors"])

    def test_unknown_numbers_exclude_existing_card_even_if_call_unlinked(self):
        tables = {"clients": [{"code": "c", "name": "client", "deleted": ""}],
                  "phones": [{"code": "c", "phone": "9101234567"}],
                  "calls": [{"id": "1", "start": "2026-11-02 12:00:00", "dir": "in", "missed": False,
                             "client_code": "", "phone": "9101234567"},
                            {"id": "2", "start": "2026-11-02 13:00:00", "dir": "in", "missed": False,
                             "client_code": "", "phone": "9100000000"}]}
        d = M.Data.from_tables(tables, {})
        f = M.Filters(date(2026, 11, 1), date(2026, 11, 30))
        rows = M.problem_rows(d, "unknown_numbers", f, datetime(2026, 12, 2))
        self.assertEqual([x["id"] for x in rows], ["2"])
        q = {x["key"]: x for x in P.quality(d, f, datetime(2026, 12, 2))["items"]}
        self.assertEqual(q["unknown_numbers"]["count"], 1)

    def test_pending_callback_not_called_final_failure(self):
        now = datetime(2026, 11, 13, 13)
        def row(id_, dt):
            return {"УИД": id_, "Начало": dt, "Окончание": dt, "Направление": 0,
                    "Длительность": 0, "Менеджер": "", "КлиентКод": "", "Клиент": "",
                    "Линия": "", "С": "+79101112233", "На": ""}
        rows = C.calls_table([row("old", now - timedelta(hours=73)), row("new", now - timedelta(hours=1))],
                             Directions.parse("0", "1"), now)
        self.assertEqual({x["id"]: x["callback"] for x in rows}, {"old": "нет", "new": "ожидание"})

    def test_paid_totals_include_refund_instead_of_cash_maximum(self):
        d = M.Data.from_tables({
            "orders": [{"number": "1", "date": "2026-11-01", "created": "2026-11-01",
                        "issued": "2026-11-02", "amount": 1000}],
            "payments": [{"date": "2026-11-02", "basis_kind": "ЗН", "basis_number": "1", "amount": 1000}],
            "paid": [{"number": "1", "amount": 700}]}, {})
        unpaid = M.unpaid_orders(d, M.Filters(date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual([(o["paid"], o["debt"]) for o in unpaid], [(700, 300)])

    def test_light_refresh_replaces_full_orders_paid_and_works(self):
        old = {"orders": [{"number": "old"}], "paid": [{"number": "1", "amount": 0}],
               "works": [{"day": "old"}]}
        new = {"orders": [{"number": "future"}], "paid": [{"number": "1", "amount": 100}],
               "works": [{"day": "new"}]}
        merged, meta = C.merge_light(old, {"errors": {}}, new,
                                     {"errors": {}, "collected_at": "2026-12-02 19:00:00", "to": "2026-12-02",
                                      "cutoffs": {"orders": "2026-11-02 00:00:00"}})
        self.assertEqual(merged, new)
        self.assertEqual(meta["errors"], {})
        new_meta = {"errors": {"Оплаты по ЗН (все способы)": "error"},
                    "collected_at": "2026-12-02 19:00:00", "to": "2026-12-02", "cutoffs": {"orders": "x"}}
        merged, meta = C.merge_light(old, {"errors": {}}, new, new_meta)
        self.assertEqual(merged["paid"], old["paid"])
        self.assertIn("Оплаты по ЗН (все способы)", meta["errors"])

    def test_filtered_revenue_is_explicitly_labelled_as_total(self):
        d = M.Data.from_tables({"payments": [{"date": "2026-11-02", "amount": 200}]}, {})
        f = M.Filters(date(2026, 11, 1), date(2026, 11, 30), user="Manager")
        home = M.home(d, f, M.OWNER, datetime(2026, 12, 1))
        revenue = next(x for x in home["kpis"] if x["key"] == "revenue")
        self.assertEqual(revenue["value"], 200)
        self.assertIn("всем менеджерам", revenue["note"])


if __name__ == "__main__":
    unittest.main()
