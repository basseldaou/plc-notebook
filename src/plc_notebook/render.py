"""HTML and plain-text views of a PLC, shared by SHOW and the connection panel."""
from html import escape

from .engine.library import fmt_time

_COLORS = {"RUN": "#0a7d25", "STOP": "#8a6100", "FAULT": "#c0272d"}


def status_html(s):
    color = _COLORS[s["state"]]
    parts = [f"<b>{escape(s['name'])}</b>",
             f"<span style='background:{color};color:#fff;padding:1px 8px;border-radius:3px'>{s['state']}</span>",
             f"PLC time {fmt_time(s['time_ms'])}", f"{s['cycles']} cycles of {s['cycle_ms']} ms",
             f"scan {s['last_us'] / 1000:.2f} ms (max {s['max_us'] / 1000:.2f})", f"{s['overruns']} missed cycles"]
    out = " &nbsp; ".join(parts)
    if s["fault"]:
        f = s["fault"]
        out += (f"<div style='color:{_COLORS['FAULT']};margin-top:4px'>Fault in cycle {f['scan']}"
                f"{', ' + escape(f['where']) if f['where'] else ''}: {escape(f['message'])}"
                f" &nbsp; <code>{escape(f['text'])}</code></div>")
    return f"<div style='line-height:1.6'>{out}</div>"


def table_html(rows):
    cols = [c for c in ("name", "type", "value", "address") if c != "address" or any(r["address"] for r in rows)]
    titles = {"name": "Variable", "type": "Type", "value": "Value", "address": "Address"}
    head = "".join(f"<th style='text-align:left;padding:2px 16px 2px 0'>{titles[c]}</th>" for c in cols)
    body = []
    for r in rows:
        weight = "font-weight:600" if r["value"] == "TRUE" else ""
        body.append("<tr>" + "".join(
            f"<td style='text-align:left;padding:1px 16px 1px 0;font-family:monospace;{weight if k == 'value' else ''}'>"
            f"{escape(str(r[k]))}</td>" for k in cols) + "</tr>")
    return f"<table style='border-collapse:collapse;line-height:1.5'><tr>{head}</tr>{''.join(body)}</table>"


def snapshot_text(s):
    lines = [f"{s['name']}: {s['state']}, PLC time {fmt_time(s['time_ms'])}, {s['cycles']} cycles"]
    if s["fault"]:
        lines.append(f"Fault {s['fault']['where']}: {s['fault']['message']}")
    width = max((len(r["name"]) for r in s["variables"]), default=0)
    lines += [f"  {r['name']:<{width}} = {r['value']}" for r in s["variables"]]
    return "\n".join(lines)
