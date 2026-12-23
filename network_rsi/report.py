"""Static offline report. No JavaScript, remote resources or secrets."""
from collections import defaultdict
from html import escape
from statistics import fmean


def save_report(folder, summary, comparison, trials):
    def tr(label, m):
        return (f'<tr><td>{escape(label)}</td><td>{m["combined_score"]:.4f}</td>'
                f'<td>{m["goodput_mbps"]:.2f}</td><td>{m["loss"]:.2%}</td>'
                f'<td>{m["p99_ms"]:.3f}</td><td>{m["fairness"]:.4f}</td>'
                f'<td>{m["bg_loss"]:.2%}</td></tr>')

    def tbl(rows):
        return ('<div><table><thead><tr><th>策略 / 场景</th><th>综合分 ↑</th>'
                '<th>有效 Mb/s ↑</th><th>丢包 ↓</th><th>P99 ms ↓</th><th>公平性 ↑</th>'
                '<th>背景丢包 ↓</th></tr></thead><tbody>'+rows+'</tbody></table></div>')

    intro = {"offline": "离线联调，使用预设候选，未调用大模型",
             "deepseek": "候选由 DeepSeek API 提供"}.get(summary["mode"], "本地候选回放，未调用大模型")
    skipped = "".join(
        f'<li>记录 {i}（{"重复" if "duplicate_of" in t else "拒绝"}）　{escape(t["rejection"])}</li>'
        for i,t in enumerate(trials) if "rejection" in t)
    if skipped:
        skipped = f"<section><h2>跳过仿真的候选</h2><ol>{skipped}</ol></section>"
    dev = "".join(tr(f"记录 {i}" if i else "等权基线", x["metrics"])
                  for i,x in enumerate(trials) if x["metrics"].get("valid"))
    valid = "".join(tr(tag,summary["validation"][k])
                    for tag,k in [("等权基线","baseline"),("开发集最优策略","winner")])
    bycase=defaultdict(dict)
    for k,item in comparison.items():
        for row in item["observations"]:
            bycase[row["case"]].setdefault(k,[]).append(row)
    detail=""
    for case,sides in bycase.items():
        for key,tag in [("baseline","基线"),("winner","获选")]:
            rs=sides[key]
            detail+=tr(f'{case}  {tag}  A={rs[0]["weight_a"]:.1%}',
                       {m:fmean(r["metrics"][m] for r in rs) for m in rs[0]["metrics"]})
    policy=escape((folder/"best/best_program.py").read_text(encoding="utf8"))
    (folder/"report.html").write_text(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>RSI-Network 仿真报告</title>
<style>body{{max-width:990px;margin:40px auto;padding:0 20px;font:16px/1.65 'Segoe UI','Microsoft YaHei',sans-serif;color:#193449}}
h1{{letter-spacing:-1px;margin:6px 0}}header,b{{color:#046c63}}h2{{font-size:20px;margin:26px 0 8px}}
div,pre{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap;font-size:14px}}
td,th{{text-align:right;padding:10px;border-bottom:1px solid #dbe4eb}}td:first-child,th:first-child{{text-align:left}}
th,pre{{color:white;background:#163d51}}tr:nth-child(even){{background:#eef7f6}}pre{{padding:17px;font-size:14px}}
small{{color:#546677}}section{{break-inside:avoid}}</style>
<header>RSI-NETWORK　/　ADRS + ns-3</header><h1>双路径负载均衡实验</h1>
<b>{intro}</b><br><small>{escape(summary["engine"])}　{escape(folder.name)}　有效候选 {summary["valid_children"]} / {summary["rounds"]}</small>
<section><h2>独立验证集对比</h2>{tbl(valid)}
<p>OpenEvolve 只按开发集综合分选出策略。固定策略后，在其他流量场景和种子上分别复测它和等权基线。</p></section>
<section><h2>分场景表现</h2>{tbl(detail)}</section>
<section><h2>开发集有效记录</h2>{tbl(dev)}</section>{skipped}
<section><h2>开发集最优策略</h2><pre>{policy}</pre></section>
<p>表中指标按场景和种子等权平均。P99 为各次仿真前景已收包时延的第 99 百分位数的均值。综合分考虑前景交付率、尾时延、公平性和背景交付率。结果适用于此双链路开环仿真。</p></html>""",encoding="utf8")
