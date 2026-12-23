import unittest
from datetime import date
from decimal import Decimal as D
from modules.wallet_performance import series

class WalletPerformanceTests(unittest.TestCase):
    def test_new_capital_does_not_become_return(self):
        days=[date(2026,12,d) for d in (14,15,16)]
        events=[dict(id=1,wallet_id=1,ticker="PETR4",quantity=D(1),effective_date=days[0],kind="stocks"),
                dict(id=2,wallet_id=1,ticker="PETR4",quantity=D(2),effective_date=days[1],kind="stocks")]
        prices={("PETR4",d):D(p) for d,p in zip(days,("10","11","12.1"))}
        result=series(events,prices,{d:D(".04") for d in days},{"1":"Principal"})
        data={s["name"]:s["values"] for s in result["series"]}
        self.assertEqual(data["Principal"],[0.0,10.0,21.0])
        self.assertEqual(data["CDI"],[0.0,0.04,0.080016])
    def test_single_wallet_classes(self):
        days=[date(2026,12,d) for d in (14,15)]
        events=[dict(id=1,wallet_id=1,ticker="PETR4",quantity=D(1),effective_date=days[0],kind="stocks"),
                dict(id=2,wallet_id=2,ticker="VALE3",quantity=D(1),effective_date=days[0],kind="stocks")]
        prices={("PETR4",days[0]):D(10),("PETR4",days[1]):D(9)}
        data=series(events,prices,{d:D(".04") for d in days},{"stocks":"Ações"},{1})
        self.assertEqual(data["series"][0]["name"],"Ações")
        self.assertEqual(data["series"][0]["values"],[0.0,-10.0])
    def test_no_prices_no_fake_return(self):
        d=date(2026,12,14)
        self.assertEqual(series([],{}, {d:D(".04")}, {})["series"],[])


class PortfolioTableSortTests(unittest.TestCase):
    ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]

    def test_dashboard_assets_table_sortable_headers_and_actions_preserved(self):
        from html.parser import HTMLParser

        markup = (self.ROOT / "templates/pages/dashboard.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/static/js/portfolio_table_sort.js"></script>', markup)
        self.assertIn("initPortfolioTableSort", markup)
        self.assertIn("portfolioSortController.reapply()", markup)
        self.assertIn(".sort-header-btn:focus-visible", markup)
        self.assertIn("cursor: pointer;", markup)
        self.assertIn("openEditModal(", markup)
        self.assertIn("deleteAsset(", markup)

        class TableHeaderParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_target_table = False
                self.in_thead = False
                self.current_th = None
                self.current_btn = False
                self.has_indicator = False
                self.headers = []

            def handle_starttag(self, tag, attrs):
                attr_map = dict(attrs)
                if tag == "table" and attr_map.get("id") == "portfolio-assets-table":
                    self.in_target_table = True
                elif self.in_target_table and tag == "thead":
                    self.in_thead = True
                elif self.in_target_table and self.in_thead and tag == "th":
                    self.current_th = {"attrs": attr_map, "text": "", "has_btn": False, "has_indicator": False}
                elif self.current_th is not None and tag == "button" and "sort-header-btn" in attr_map.get("class", ""):
                    self.current_th["has_btn"] = True
                    self.current_th["btn_type"] = attr_map.get("type")
                elif self.current_th is not None and tag == "span" and "sort-indicator" in attr_map.get("class", ""):
                    self.current_th["has_indicator"] = True

            def handle_data(self, data):
                if self.current_th is not None:
                    self.current_th["text"] += data

            def handle_endtag(self, tag):
                if self.current_th is not None and tag == "th":
                    self.current_th["text"] = " ".join(self.current_th["text"].split())
                    self.headers.append(self.current_th)
                    self.current_th = None
                elif self.in_target_table and tag == "thead":
                    self.in_thead = False
                elif self.in_target_table and tag == "table":
                    self.in_target_table = False

        parser = TableHeaderParser()
        parser.feed(markup)
        self.assertEqual(len(parser.headers), 12)

        expected_sortable = [
            ("Ticker", "ticker", "text", "0"),
            ("Classe", "classe", "text", "1"),
            ("Carteira", "wallet_name", "text", "2"),
            ("Qtd", "quantity", "numeric", "3"),
            ("Preco Medio", "avg_price", "numeric", "4"),
            ("Preco Atual", "current_price", "numeric", "5"),
            ("Investido", "invested", "numeric", "6"),
            ("Valor Atual", "current_value", "numeric", "7"),
            ("Rentab.", "gain_pct", "numeric", "8"),
            ("DY", "dy", "numeric", "9"),
            ("Div. Est.", "est_dividends", "numeric", "10"),
        ]
        for th, (label, col, stype, idx) in zip(parser.headers[:11], expected_sortable):
            self.assertEqual(th["text"], label)
            self.assertEqual(th["attrs"].get("data-sort-col"), col)
            self.assertEqual(th["attrs"].get("data-sort-type"), stype)
            self.assertEqual(th["attrs"].get("data-col-index"), idx)
            self.assertEqual(th["attrs"].get("aria-sort"), "none")
            self.assertTrue(th["has_btn"])
            self.assertEqual(th["btn_type"], "button")
            self.assertTrue(th["has_indicator"])

        actions_th = parser.headers[11]
        self.assertEqual(actions_th["text"], "Ações")
        self.assertNotIn("data-sort-col", actions_th["attrs"])
        self.assertNotIn("aria-sort", actions_th["attrs"])
        self.assertFalse(actions_th["has_btn"])

    def test_portfolio_table_sort_js_contract_and_node_execution(self):
        import shutil
        import subprocess

        js_path = self.ROOT / "static/js/portfolio_table_sort.js"
        js_src = js_path.read_text(encoding="utf-8")
        for symbol in (
            "parseNumericValue",
            "parseTextValue",
            "comparePtBr",
            "compareEntries",
            "nextSortState",
            "sortRecords",
            "initPortfolioTableSort",
            "aria-sort",
            "localeCompare",
        ):
            self.assertIn(symbol, js_src)

        node = shutil.which("node")
        if not node:
            return

        syntax = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        harness = r"""
const assert = require("assert");
const Sort = require(process.argv[1]);

// 1. Numeric parsing (BRL, thousand dots, decimal commas, %, signs, missing tokens)
assert.strictEqual(Sort.parseNumericValue("R$ 1.234,56"), 1234.56);
assert.strictEqual(Sort.parseNumericValue("R$\u00A0100.000,00"), 100000);
assert.strictEqual(Sort.parseNumericValue("-12,34%"), -12.34);
assert.strictEqual(Sort.parseNumericValue("+8.50%"), 8.5);
assert.strictEqual(Sort.parseNumericValue("0,00%"), 0);
assert.strictEqual(Sort.parseNumericValue(42.5), 42.5);
for (const bad of [null, undefined, NaN, "", "-", "—", "Indisponível", "Sem cotação"]) {
  assert.strictEqual(Sort.parseNumericValue(bad), null);
}

// 2. Click state machine: 1st click desc -> 2nd click asc -> 3rd click desc; switching col -> desc
let st = { col: null, dir: null };
st = Sort.nextSortState(st, "current_value");
assert.deepStrictEqual(st, { col: "current_value", dir: "desc" });
st = Sort.nextSortState(st, "current_value");
assert.deepStrictEqual(st, { col: "current_value", dir: "asc" });
st = Sort.nextSortState(st, "current_value");
assert.deepStrictEqual(st, { col: "current_value", dir: "desc" });
st = Sort.nextSortState(st, "dy");
assert.deepStrictEqual(st, { col: "dy", dir: "desc" });

// 3. Record sorting: numeric desc -> asc with nulls always at end and deterministic TICKER tie-break
const items = [
  { ticker: "VALE3", classe: "Acao", wallet_name: "Principal", gain_pct: "—", dy: "-" },
  { ticker: "XPML11", classe: "FII", wallet_name: "Renda", gain_pct: "+12.50%", dy: "9.80%" },
  { ticker: "BTLG11", classe: "FII", wallet_name: "Renda", gain_pct: "+12.50%", dy: "10.20%" },
  { ticker: "PETR4", classe: "Acao", wallet_name: "Principal", gain_pct: "-4.20%", dy: "14.10%" },
  { ticker: "HGLG11", classe: "FII", wallet_name: "Principal", gain_pct: "0.00%", dy: "Indisponível" }
];
assert.deepStrictEqual(
  Sort.sortRecords(items, "gain_pct", "numeric", "desc").map(r => r.ticker),
  ["BTLG11", "XPML11", "HGLG11", "PETR4", "VALE3"]
);
assert.deepStrictEqual(
  Sort.sortRecords(items, "gain_pct", "numeric", "asc").map(r => r.ticker),
  ["PETR4", "HGLG11", "BTLG11", "XPML11", "VALE3"]
);

// 4. Text sorting: desc -> asc with deterministic TICKER tie-break on equal CLASSE / CARTEIRA
assert.deepStrictEqual(
  Sort.sortRecords(items, "classe", "text", "desc").map(r => r.ticker),
  ["BTLG11", "HGLG11", "XPML11", "PETR4", "VALE3"]
);
assert.deepStrictEqual(
  Sort.sortRecords(items, "classe", "text", "asc").map(r => r.ticker),
  ["PETR4", "VALE3", "BTLG11", "HGLG11", "XPML11"]
);

// 5. DOM table wiring: 1st click desc, 2nd click asc, aria-sort + arrows, Preco Atual subtitle ignored, edit/delete buttons preserved
function makeEl(tag, attrs = {}, children = []) {
  const listeners = {};
  const el = {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    attributes: { ...attrs },
    childNodes: [],
    children: [],
    parentNode: null,
    _text: "",
    get textContent() {
      if (this.childNodes.length === 0) return this._text;
      return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
    },
    set textContent(v) {
      this._text = String(v);
      this.childNodes = [];
      this.children = [];
    },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null; },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); },
    appendChild(child) {
      if (child.parentNode && child.parentNode.children) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
        const cidx = child.parentNode.childNodes.indexOf(child);
        if (cidx >= 0) child.parentNode.childNodes.splice(cidx, 1);
      }
      child.parentNode = this;
      this.childNodes.push(child);
      if (child.nodeType === 1) this.children.push(child);
      return child;
    },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    click() {
      const ev = { target: this, stopPropagation() { this._stopped = true; } };
      for (const fn of (listeners.click || [])) fn(ev);
    },
    contains(target) {
      if (target === this) return true;
      return this.children.some(c => typeof c.contains === "function" && c.contains(target));
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const visit = node => {
        for (const ch of node.children) {
          if (sel === "tbody" && ch.tagName === "TBODY") out.push(ch);
          else if (sel === "tr" && ch.tagName === "TR") out.push(ch);
          else if (sel === ".sort-indicator" && (ch.getAttribute("class") || "").includes("sort-indicator")) out.push(ch);
          else if (sel === ".sort-header-btn" && (ch.getAttribute("class") || "").includes("sort-header-btn")) out.push(ch);
          else if (sel === "thead th[data-sort-col]" && ch.tagName === "TH" && ch.hasAttribute("data-sort-col")) out.push(ch);
          else if (sel === "td[colspan]" && ch.tagName === "TD" && ch.hasAttribute("colspan")) out.push(ch);
          visit(ch);
        }
      };
      visit(this);
      return out;
    }
  };
  for (const c of children) {
    if (typeof c === "string") el.childNodes.push({ nodeType: 3, nodeValue: c });
    else el.appendChild(c);
  }
  return el;
}

const cols = [
  ["ticker", "text", 0],
  ["current_price", "numeric", 1],
  ["current_value", "numeric", 2],
];
const ths = cols.map(([col, type, idx]) => {
  const ind = makeEl("span", { class: "sort-indicator" });
  const btn = makeEl("button", { class: "sort-header-btn", type: "button" }, [makeEl("span", {}, [col]), ind]);
  return makeEl("th", { "data-sort-col": col, "data-sort-type": type, "data-col-index": String(idx), "aria-sort": "none" }, [btn]);
});
const actionsTh = makeEl("th", {}, ["Ações"]);
const thead = makeEl("thead", {}, [makeEl("tr", {}, [...ths, actionsTh])]);

function makeRow(ticker, priceText, dateSub, valText) {
  const editBtn = makeEl("button", { onclick: `openEditModal('${ticker}')` }, ["edit"]);
  const delBtn = makeEl("button", { onclick: `deleteAsset('${ticker}')` }, ["del"]);
  return makeEl("tr", {}, [
    makeEl("td", {}, [ticker]),
    makeEl("td", {}, [priceText, makeEl("div", { class: "text-xs" }, [dateSub])]),
    makeEl("td", {}, [valText]),
    makeEl("td", {}, [editBtn, delBtn])
  ]);
}

const r1 = makeRow("HGLG11", "R$ 160,00", "2026-12-21", "R$ 1.600,00");
const r2 = makeRow("PETR4", "Indisponível", "Sem cotação", "Indisponível");
const r3 = makeRow("BOVA11", "R$ 125,50", "2026-12-21", "R$ 2.510,00");
const editRef = r3.children[3].children[0];
const delRef = r3.children[3].children[1];
const tbody = makeEl("tbody", {}, [r1, r2, r3]);
const table = makeEl("table", {}, [thead, tbody]);

const ctrl = Sort.initPortfolioTableSort(table);
// 1st click on Preco Atual -> desc (160.00, 125.50, Indisponível at end!)
ths[1].querySelector(".sort-header-btn").click();
assert.strictEqual(ths[1].getAttribute("aria-sort"), "descending");
assert.strictEqual(ths[1].querySelector(".sort-indicator").textContent, "▼");
assert.deepStrictEqual(tbody.children.map(r => r.children[0].textContent), ["HGLG11", "BOVA11", "PETR4"]);

// 2nd click on Preco Atual -> asc (125.50, 160.00, Indisponível STILL at end!)
ths[1].querySelector(".sort-header-btn").click();
assert.strictEqual(ths[1].getAttribute("aria-sort"), "ascending");
assert.strictEqual(ths[1].querySelector(".sort-indicator").textContent, "▲");
assert.deepStrictEqual(tbody.children.map(r => r.children[0].textContent), ["BOVA11", "HGLG11", "PETR4"]);

// Action buttons preserved identically on reordered row
assert.strictEqual(tbody.children[0].children[3].children[0], editRef);
assert.strictEqual(tbody.children[0].children[3].children[1], delRef);
assert.strictEqual(editRef.getAttribute("onclick"), "openEditModal('BOVA11')");
assert.strictEqual(delRef.getAttribute("onclick"), "deleteAsset('BOVA11')");
"""
        run = subprocess.run([node, "-e", harness, str(js_path)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)


from tests.test_scope import ScopeTests  # noqa: F401 — run Scope regression tests in CI


if __name__ == "__main__":
    unittest.main()
