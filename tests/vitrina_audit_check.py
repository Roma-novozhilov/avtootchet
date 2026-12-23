"""Regression checks for the production reconciliation findings."""
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from avtootchet.marketing.export import Directions
from avtootchet.vitrina import collect as C, metrics as M, people as P
from avtootchet.vitrina.db import read_db, write_db
from avtootchet.vitrina.internal_calls import CallExclusions
from avtootchet.vitrina.server import Store


class InternalCallsChecks(unittest.TestCase):
    month = M.Filters(date(2026, 11, 1), date(2026, 11, 30))
    rules = CallExclusions(codes=frozenset({"01"}))

    @staticmethod
    def call(id_, code, phone, direction="in", dur=60, line="21"):
        return {"id": str(id_), "start": f"2026-11-02 10:{id_:02}:00", "dir": direction,
                "dur": dur, "missed": direction == "in" and dur == 0, "user": "Иванов И.",
                "client_code": code, "client": "Иванов И." if code else "", "phone": phone, "line": line}

    def test_manager_and_namesake_remain_but_staff_calls_are_not_in_kpis(self):
        tables = {"clients": [{"code": "01", "name": "Иванов И."}, {"code": "02", "name": "Иванов И."}],
                  "phones": [{"code": "01", "phone": "9000000001"}],
                  "calls": [self.call(1, "01", "", dur=0), self.call(2, "", "9000000001", "out", line="22"),
                            self.call(3, "02", "9000000002", dur=90), self.call(4, "01", "9000000001", dur=180)],
                  "orders": [{"number": "1", "date": "2026-11-03", "created": "2026-11-03",
                              "issued": "", "client_code": "02", "author": "Иванов И."}],
                  "payments": [{"date": "2026-11-03", "amount": 101}]}
        d = M.Data.from_tables(tables, {}, exclusions=self.rules)
        self.assertEqual(list(d.calls_by_id), ["3"])
        self.assertEqual(set(d.calls_by_person), {"c:02"})
        self.assertEqual(len(tables["calls"]), 4)
        self.assertEqual(d.payments[0]["amount"], 101)
        for role in (M.OWNER, M.MARKETER):
            report = M.managers(d, self.month, role)
            self.assertEqual(report["internal_calls"], {"total": 3, "incoming": 2, "outgoing": 1})
            row, = report["managers"]
            self.assertEqual((row["name"], row["answered"], row["missed"], row["outgoing"]),
                             ("Иванов И.", 1, 0, 0))
            self.assertEqual((row["talk_avg"], row["conversion"], row["orders"]), (90, 100, 1))
        f = M.Filters(self.month.d1, self.month.d2, line="линия …22")
        self.assertEqual(M.managers(d, f, M.OWNER)["internal_calls"]["total"], 1)
        self.assertEqual(M.managers(d, f.previous(), M.OWNER)["internal_calls"]["total"], 0)
        self.assertEqual(M.telephony(d, self.month)["incoming"], 1)
        self.assertEqual(P.people_summary(d, self.month)["people"], 1)
        self.assertEqual(P.call_accounting(d, self.month)["stats"]["total"], 1)
        self.assertEqual(len(P.funnel(d, self.month, datetime(2026, 12, 1))["rows"]), 1)
        self.assertEqual(M.list_rows(d, "missed", self.month, M.OWNER, datetime(2026, 12, 1))["rows"], [])
        self.assertNotIn("internal_calls", M.managers(M.Data.from_tables(tables, {}), self.month, M.OWNER))

    def test_shared_number_does_not_close_a_clients_missed_call(self):
        phone = "9000000000"
        tables = {"phones": [{"code": "01", "phone": phone}, {"code": "02", "phone": phone}],
                  "calls": [dict(self.call(1, "02", phone, dur=0), callback="да", callback_min=1),
                            self.call(2, "01", phone, "out"), self.call(3, "", phone, dur=0)]}
        for at, expected in [("2026-11-04", "ожидание"), ("2026-11-06", "нет")]:
            d = M.Data.from_tables(tables, {"collected_at": at}, exclusions=self.rules)
            self.assertEqual([(c["callback"], c["callback_min"]) for c in d.calls], [(expected, "")] * 2)
        self.assertEqual(M.call_kpis(d, self.month)["no_callback"], 2)
        tables["calls"].append(self.call(6, "02", phone, "out"))
        d = M.Data.from_tables(tables, {}, exclusions=self.rules)
        self.assertEqual(d.calls_by_id["1"]["callback_min"], 5)
        self.assertEqual(tables["calls"][0]["callback_min"], 1)

    def test_local_numbers_reload_without_writing_the_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vitrina.db"
            tables = {"calls": [self.call(1, "02", "9001234567"), self.call(2, "", "9001234567", "out"),
                                self.call(3, "03", "9011234567"), self.call(4, "", "4567")]}
            write_db(path, tables, {})
            store = Store(path)
            self.assertEqual(len(store.get().calls), 4)
            store.rules_path.write_text(json.dumps({"phones": ["+7 (900) 123-45-67", "89001234567"]}))
            d = store.get()
            self.assertEqual(list(d.calls_by_id), ["3", "4"])
            self.assertNotIn("9001234567", json.dumps(d.meta))
            store.rules_path.write_text('{"phones":["4567"]}')
            with self.assertRaises(ValueError):
                CallExclusions.load(store.rules_path)
            store._mtime = None
            self.assertEqual(len(store.get().calls), 2)
            self.assertIn("Исключения звонков", store.get().meta["errors"])
            store.rules_path.unlink()
            self.assertEqual(len(store.get().calls), 4)
            self.assertEqual(len(read_db(path)[0]["calls"]), 4)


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
