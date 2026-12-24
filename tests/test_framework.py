"""End-to-end verification tests for FinResearch OS: Risk Engine + Local Stdio MCP Server."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.framework.evaluate_predictions import evaluate_predictions_and_calibrate
from src.framework.risk_engine import evaluate_signal_oos


def test_risk_engine_on_real_skhynix_data() -> dict:
    df = pd.read_csv(ROOT / "data/processed/skhynix_factors_6m.csv", parse_dates=["date"])
    # Simple out-of-sample defensive trend rule: only hold when close > MA20
    df["trend_ma20_sig"] = (df["close"] > df["ma20"]).astype(float)
    res = evaluate_signal_oos(
        df=df,
        signal_col="trend_ma20_sig",
        market="KR",
        target_ann_vol=0.20,
        max_dd_limit=0.10,
    )
    assert res["trading_days"] == len(df)
    assert res["strategy_max_drawdown_pct"] > res["benchmark_max_drawdown_pct"], (
        "Vol-targeted + MDD-breaker strategy should dramatically cut max drawdown vs buy-and-hold"
    )
    return res


def test_mcp_stdio_protocol() -> dict:
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "mcp_server/fin_memory_mcp.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_knowledge", "arguments": {"query": "pykrx", "category": "pitfalls"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "list_verified_tools", "arguments": {"market": "CN_ASHARE"}},
        },
    ]
    payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    out, err = proc.communicate(payload, timeout=15)
    assert proc.returncode == 0, f"MCP server exited with {proc.returncode}: {err}"
    responses = [json.loads(line) for line in out.strip().splitlines() if line.strip()]
    assert len(responses) == 4, f"Expected 4 responses, got {len(responses)}"
    assert responses[0]["result"]["serverInfo"]["name"] == "fin-memory"
    tools = [t["name"] for t in responses[1]["result"]["tools"]]
    assert len(tools) == 6
    pitfall_hits = json.loads(responses[2]["result"]["content"][0]["text"])["pitfalls"]
    assert len(pitfall_hits) >= 1 and pitfall_hits[0]["topic"] == "pykrx_unauth_breakage"
    cn_tools = json.loads(responses[3]["result"]["content"][0]["text"])["tools"]
    assert len(cn_tools) >= 2
    return {"tools_registered": tools, "pitfall_hits": len(pitfall_hits), "cn_ashare_tools": len(cn_tools)}


if __name__ == "__main__":
    risk_res = test_risk_engine_on_real_skhynix_data()
    mcp_res = test_mcp_stdio_protocol()
    cal_res = evaluate_predictions_and_calibrate(root=ROOT, write_back=False)
    assert cal_res["ledger_summary"]["total_predictions"] >= 4
    print("=== RISK ENGINE OOS VERIFICATION ===")
    print(json.dumps(risk_res, ensure_ascii=False, indent=2))
    print("=== MCP STDIO SERVER VERIFICATION ===")
    print(json.dumps(mcp_res, ensure_ascii=False, indent=2))
    print("=== PREDICTION CALIBRATOR VERIFICATION ===")
    print(json.dumps(cal_res["ledger_summary"], ensure_ascii=False, indent=2))
    print("ALL FRAMEWORK TESTS PASSED.")
