#!/usr/bin/env python3
"""FinResearch OS Local Stdio MCP Server (JSON-RPC 2.0, zero external MCP SDK deps).

Exposes structured tools so any AI session in this project can:
1. search_knowledge      — Query pitfalls, market playbooks, and prediction ledger
2. log_pitfall           — Record newly discovered API/data/accounting pitfalls
3. list_verified_tools   — List verified data sources & GitHub libraries by market
4. register_tool         — Register or update a verified data tool/endpoint
5. log_prediction        — Record a timestamped directional call for objective win-rate grading
6. evaluate_strategy_risk — Run strict T+1 OOS backtest & Max-Drawdown risk engine on a CSV
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR = ROOT_DIR / "knowledge"
PITFALLS_FILE = KNOWLEDGE_DIR / "pitfalls.jsonl"
TOOLS_FILE = KNOWLEDGE_DIR / "tools_registry.json"
PREDICTIONS_FILE = KNOWLEDGE_DIR / "predictions_ledger.jsonl"
PLAYBOOKS_FILE = KNOWLEDGE_DIR / "market_playbooks.md"

sys.path.insert(0, str(ROOT_DIR))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def tool_search_knowledge(args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip().lower()
    category = str(args.get("category") or "all").lower()
    results: dict[str, Any] = {}

    if category in ("all", "pitfalls"):
        pitfalls = _read_jsonl(PITFALLS_FILE)
        if query:
            pitfalls = [p for p in pitfalls if query in json.dumps(p, ensure_ascii=False).lower()]
        results["pitfalls"] = pitfalls

    if category in ("all", "predictions"):
        preds = _read_jsonl(PREDICTIONS_FILE)
        if query:
            preds = [p for p in preds if query in json.dumps(p, ensure_ascii=False).lower()]
        results["predictions"] = preds

    if category in ("all", "playbooks") and PLAYBOOKS_FILE.exists():
        text = PLAYBOOKS_FILE.read_text(encoding="utf-8")
        if not query or query in text.lower():
            results["playbooks_excerpt"] = text[:3000]

    return results


def tool_log_pitfall(args: dict[str, Any]) -> dict[str, Any]:
    record = {
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "market": str(args.get("market", "GLOBAL")).upper(),
        "topic": str(args["topic"]),
        "symptom": str(args["symptom"]),
        "root_cause": str(args["root_cause"]),
        "solution": str(args["solution"]),
        "severity": str(args.get("severity", "medium")).lower(),
    }
    _append_jsonl(PITFALLS_FILE, record)
    return {"status": "logged", "record": record}


def tool_list_verified_tools(args: dict[str, Any]) -> dict[str, Any]:
    market = str(args.get("market") or "").strip().upper()
    if not TOOLS_FILE.exists():
        return {"tools": []}
    data = json.loads(TOOLS_FILE.read_text(encoding="utf-8"))
    tools = data.get("tools", [])
    if market:
        tools = [t for t in tools if market in str(t.get("market", "")).upper()]
    return {"updated_at": data.get("updated_at"), "count": len(tools), "tools": tools}


def tool_register_tool(args: dict[str, Any]) -> dict[str, Any]:
    TOOLS_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(TOOLS_FILE.read_text(encoding="utf-8")) if TOOLS_FILE.exists() else {"tools": []}
    entry = {
        "name": str(args["name"]),
        "market": str(args.get("market", "GLOBAL")).upper(),
        "kind": str(args.get("kind", "data_source")),
        "status": str(args.get("status", "verified_working")),
        "auth_required": bool(args.get("auth_required", False)),
        "endpoint_or_pkg": str(args.get("endpoint_or_pkg", "")),
        "notes": str(args.get("notes", "")),
    }
    tools = [t for t in data.get("tools", []) if t.get("name") != entry["name"]]
    tools.append(entry)
    data["tools"] = tools
    data["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    TOOLS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "registered", "entry": entry}


def tool_log_prediction(args: dict[str, Any]) -> dict[str, Any]:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    existing = _read_jsonl(PREDICTIONS_FILE)
    pred_id = f"PRED-{today.replace('-', '')}-{len(existing) + 1:02d}"
    record = {
        "id": pred_id,
        "logged_at": today,
        "ticker": str(args["ticker"]),
        "market": str(args.get("market", "CN_ASHARE")).upper(),
        "horizon_days": int(args.get("horizon_days", 20)),
        "review_due": str(args.get("review_due", "")),
        "direction": str(args["direction"]),
        "expected_pct_low": float(args["expected_pct_low"]),
        "expected_pct_high": float(args["expected_pct_high"]),
        "weighted_expected_pct": float(args.get("weighted_expected_pct", 0.0)),
        "thesis": str(args["thesis"]),
        "falsification": str(args["falsification"]),
        "status": "open",
        "actual_pct": None,
        "grade": None,
    }
    _append_jsonl(PREDICTIONS_FILE, record)
    return {"status": "logged", "record": record}


def tool_evaluate_strategy_risk(args: dict[str, Any]) -> dict[str, Any]:
    import pandas as pd
    from src.framework.risk_engine import evaluate_signal_oos

    csv_path = Path(args["csv_path"])
    if not csv_path.is_absolute():
        csv_path = ROOT_DIR / csv_path
    df = pd.read_csv(csv_path)
    return evaluate_signal_oos(
        df=df,
        signal_col=str(args["signal_col"]),
        close_col=str(args.get("close_col", "close")),
        market=str(args.get("market", "CN_ASHARE")),
        target_ann_vol=float(args.get("target_ann_vol", 0.20)),
        max_dd_limit=float(args.get("max_dd_limit", 0.12)),
    )


TOOL_DEFS = [
    {
        "name": "search_knowledge",
        "description": "Search accumulated financial pitfalls, market playbooks, and past prediction records in this project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional keyword filter (case-insensitive)."},
                "category": {"type": "string", "enum": ["all", "pitfalls", "predictions", "playbooks"]},
            },
        },
    },
    {
        "name": "log_pitfall",
        "description": "Record a newly discovered API breakage, data trap, or accounting pitfall into knowledge/pitfalls.jsonl.",
        "inputSchema": {
            "type": "object",
            "required": ["topic", "symptom", "root_cause", "solution"],
            "properties": {
                "market": {"type": "string"},
                "topic": {"type": "string"},
                "symptom": {"type": "string"},
                "root_cause": {"type": "string"},
                "solution": {"type": "string"},
                "severity": {"type": "string", "enum": ["low", "medium", "high"]},
            },
        },
    },
    {
        "name": "list_verified_tools",
        "description": "List verified free data sources, APIs, and GitHub quant libraries registered in this project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "market": {"type": "string", "description": "Optional market filter: CN_ASHARE, KR, US_GLOBAL, GLOBAL_NEWS"},
            },
        },
    },
    {
        "name": "register_tool",
        "description": "Register or update a verified market data source, filing portal, or open-source quant tool.",
        "inputSchema": {
            "type": "object",
            "required": ["name", "market", "status"],
            "properties": {
                "name": {"type": "string"},
                "market": {"type": "string"},
                "kind": {"type": "string"},
                "status": {"type": "string"},
                "auth_required": {"type": "boolean"},
                "endpoint_or_pkg": {"type": "string"},
                "notes": {"type": "string"},
            },
        },
    },
    {
        "name": "log_prediction",
        "description": "Record a timestamped directional forecast with falsification criteria for future objective win-rate calibration.",
        "inputSchema": {
            "type": "object",
            "required": ["ticker", "direction", "expected_pct_low", "expected_pct_high", "thesis", "falsification"],
            "properties": {
                "ticker": {"type": "string"},
                "market": {"type": "string"},
                "horizon_days": {"type": "integer"},
                "review_due": {"type": "string"},
                "direction": {"type": "string"},
                "expected_pct_low": {"type": "number"},
                "expected_pct_high": {"type": "number"},
                "weighted_expected_pct": {"type": "number"},
                "thesis": {"type": "string"},
                "falsification": {"type": "string"},
            },
        },
    },
    {
        "name": "evaluate_strategy_risk",
        "description": "Run strict T+1 Walk-Forward out-of-sample backtest & Max-Drawdown risk control evaluation on a CSV dataset.",
        "inputSchema": {
            "type": "object",
            "required": ["csv_path", "signal_col"],
            "properties": {
                "csv_path": {"type": "string"},
                "signal_col": {"type": "string"},
                "close_col": {"type": "string"},
                "market": {"type": "string", "enum": ["CN_ASHARE", "KR", "US"]},
                "target_ann_vol": {"type": "number"},
                "max_dd_limit": {"type": "number"},
            },
        },
    },
]

TOOL_HANDLERS = {
    "search_knowledge": tool_search_knowledge,
    "log_pitfall": tool_log_pitfall,
    "list_verified_tools": tool_list_verified_tools,
    "register_tool": tool_register_tool,
    "log_prediction": tool_log_prediction,
    "evaluate_strategy_risk": tool_evaluate_strategy_risk,
}


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fin-memory", "version": "0.1.0"},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFS}}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(name)
        if not handler:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        try:
            output = handler(arguments)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
