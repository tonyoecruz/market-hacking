(function (root, factory) {
    if (typeof module !== "undefined" && module.exports) {
        module.exports = factory();
    } else {
        root.PortfolioTableSort = factory();
    }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
    "use strict";

    const MISSING_TOKENS = new Set(["", "-", "—", "–", "+", "n/a", "indisponível", "indisponivel", "sem cotação", "sem cotacao"]);

    function parseNumericValue(raw) {
        if (raw === null || raw === undefined || typeof raw === "boolean") return null;
        if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
        const firstLine = String(raw).split(/\r?\n/)[0].trim();
        if (!firstLine || MISSING_TOKENS.has(firstLine.toLowerCase())) return null;
        let cleaned = firstLine
            .replace(/R\$/gi, "")
            .replace(/%/g, "")
            .replace(/[\s\u00A0]+/g, "");
        if (!cleaned || MISSING_TOKENS.has(cleaned.toLowerCase())) return null;

        let normalized = cleaned;
        if (cleaned.includes(",")) {
            const parts = cleaned.split(",");
            if (parts.length !== 2) return null;
            normalized = parts[0].replace(/\./g, "") + "." + parts[1];
        } else if (/^[+-]?\d{1,3}(\.\d{3}){2,}$/.test(cleaned)) {
            normalized = cleaned.replace(/\./g, "");
        }

        if (!/^[+-]?(\d+(\.\d+)?|\.\d+)$/.test(normalized)) return null;
        const value = Number(normalized);
        return Number.isFinite(value) ? value : null;
    }

    function parseTextValue(raw) {
        if (raw === null || raw === undefined || typeof raw === "boolean") return null;
        const text = String(raw).replace(/[\s\u00A0]+/g, " ").trim();
        if (!text || MISSING_TOKENS.has(text.toLowerCase())) return null;
        return text;
    }

    function comparePtBr(a, b) {
        const base = a.localeCompare(b, "pt-BR", { sensitivity: "base", numeric: true });
        if (base !== 0) return base;
        return a.localeCompare(b, "pt-BR", { sensitivity: "variant", numeric: true });
    }

    function compareTickerTieBreak(tickerA, tickerB, indexA, indexB) {
        const ta = parseTextValue(tickerA);
        const tb = parseTextValue(tickerB);
        if (ta !== null && tb !== null) {
            const c = comparePtBr(ta, tb);
            if (c !== 0) return c;
        } else if (ta === null && tb !== null) {
            return 1;
        } else if (ta !== null && tb === null) {
            return -1;
        }
        return indexA - indexB;
    }

    function nextSortState(currentState, clickedCol) {
        if (!clickedCol) return currentState || { col: null, dir: null };
        if (!currentState || currentState.col !== clickedCol) {
            return { col: clickedCol, dir: "desc" };
        }
        return {
            col: clickedCol,
            dir: currentState.dir === "desc" ? "asc" : "desc"
        };
    }

    function compareEntries(a, b, sortType, direction) {
        const dir = direction === "asc" ? "asc" : "desc";
        if (sortType === "numeric") {
            const va = parseNumericValue(a.rawValue);
            const vb = parseNumericValue(b.rawValue);
            const aMissing = va === null;
            const bMissing = vb === null;
            if (aMissing && bMissing) return compareTickerTieBreak(a.ticker, b.ticker, a.index, b.index);
            if (aMissing) return 1;
            if (bMissing) return -1;
            if (va !== vb) return dir === "desc" ? (vb - va) : (va - vb);
            return compareTickerTieBreak(a.ticker, b.ticker, a.index, b.index);
        }

        const sa = parseTextValue(a.rawValue);
        const sb = parseTextValue(b.rawValue);
        const aMissing = sa === null;
        const bMissing = sb === null;
        if (aMissing && bMissing) return compareTickerTieBreak(a.ticker, b.ticker, a.index, b.index);
        if (aMissing) return 1;
        if (bMissing) return -1;
        const cmp = comparePtBr(sa, sb);
        if (cmp !== 0) return dir === "desc" ? -cmp : cmp;
        return compareTickerTieBreak(a.ticker, b.ticker, a.index, b.index);
    }

    function sortRecords(records, col, sortType, direction) {
        const list = Array.from(records || []).map(function (item, index) {
            return {
                item: item,
                rawValue: item && Object.prototype.hasOwnProperty.call(item, col) ? item[col] : null,
                ticker: item && item.ticker != null ? item.ticker : null,
                index: index
            };
        });
        list.sort(function (a, b) {
            return compareEntries(a, b, sortType, direction);
        });
        return list.map(function (entry) { return entry.item; });
    }

    function extractCellRawValue(td) {
        if (!td) return null;
        if (typeof td.hasAttribute === "function" && td.hasAttribute("data-sort-value")) {
            return td.getAttribute("data-sort-value");
        }
        if (td.childNodes && td.childNodes.length > 0) {
            let directText = "";
            for (let i = 0; i < td.childNodes.length; i++) {
                const node = td.childNodes[i];
                if (node.nodeType === 3) {
                    directText += node.nodeValue || "";
                } else if (node.nodeType === 1 && node.tagName !== "DIV") {
                    directText += node.textContent || "";
                }
            }
            if (directText.trim()) return directText.trim();
        }
        return td.textContent != null ? String(td.textContent).trim() : null;
    }

    function updateHeaderIndicators(headers, state) {
        for (let i = 0; i < headers.length; i++) {
            const th = headers[i];
            const col = th.getAttribute("data-sort-col");
            const indicator = th.querySelector(".sort-indicator");
            const isActive = Boolean(state && state.col && col === state.col);
            if (isActive) {
                th.setAttribute("aria-sort", state.dir === "asc" ? "ascending" : "descending");
                if (indicator) indicator.textContent = state.dir === "asc" ? "▲" : "▼";
            } else {
                th.setAttribute("aria-sort", "none");
                if (indicator) indicator.textContent = "";
            }
        }
    }

    function sortTableBody(table, th, direction) {
        if (!table || !th) return;
        const tbody = table.querySelector("tbody");
        if (!tbody) return;
        const rows = Array.from(tbody.querySelectorAll("tr")).filter(function (tr) {
            return !tr.querySelector("td[colspan]");
        });
        if (rows.length <= 1) return;

        const sortType = th.getAttribute("data-sort-type") || "text";
        const explicitIdx = Number(th.getAttribute("data-col-index"));
        const colIndex = Number.isInteger(explicitIdx) && explicitIdx >= 0
            ? explicitIdx
            : Array.from(th.parentNode ? th.parentNode.children : []).indexOf(th);
        if (colIndex < 0) return;

        const entries = rows.map(function (tr, index) {
            const cells = tr.children || [];
            return {
                tr: tr,
                rawValue: extractCellRawValue(cells[colIndex]),
                ticker: extractCellRawValue(cells[0]),
                index: index
            };
        });

        entries.sort(function (a, b) {
            return compareEntries(a, b, sortType, direction);
        });

        for (let i = 0; i < entries.length; i++) {
            tbody.appendChild(entries[i].tr);
        }
    }

    function initPortfolioTableSort(table) {
        if (!table) return null;
        const headers = Array.from(table.querySelectorAll("thead th[data-sort-col]"));
        let state = { col: null, dir: null };

        function activateHeader(th) {
            const col = th.getAttribute("data-sort-col");
            if (!col) return;
            state = nextSortState(state, col);
            updateHeaderIndicators(headers, state);
            sortTableBody(table, th, state.dir);
        }

        for (let i = 0; i < headers.length; i++) {
            const th = headers[i];
            const btn = th.querySelector(".sort-header-btn");
            if (btn) {
                btn.addEventListener("click", function (ev) {
                    ev.stopPropagation();
                    activateHeader(th);
                });
            }
            th.addEventListener("click", function (ev) {
                if (btn && (ev.target === btn || (typeof btn.contains === "function" && btn.contains(ev.target)))) {
                    return;
                }
                activateHeader(th);
            });
        }

        updateHeaderIndicators(headers, state);

        return {
            getState: function () { return { col: state.col, dir: state.dir }; },
            reapply: function () {
                if (!state.col || !state.dir) return;
                const activeTh = headers.find(function (h) {
                    return h.getAttribute("data-sort-col") === state.col;
                });
                if (activeTh) {
                    updateHeaderIndicators(headers, state);
                    sortTableBody(table, activeTh, state.dir);
                }
            },
            reset: function () {
                state = { col: null, dir: null };
                updateHeaderIndicators(headers, state);
            }
        };
    }

    return {
        parseNumericValue: parseNumericValue,
        parseTextValue: parseTextValue,
        comparePtBr: comparePtBr,
        compareEntries: compareEntries,
        nextSortState: nextSortState,
        sortRecords: sortRecords,
        extractCellRawValue: extractCellRawValue,
        initPortfolioTableSort: initPortfolioTableSort
    };
});
