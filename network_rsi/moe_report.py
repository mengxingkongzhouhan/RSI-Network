"""Build a local, standalone comparison from the frozen MoE experiment."""
from html import escape
import json
from statistics import geometric_mean

from network_rsi.algorithms import NAMES
from network_rsi.evaluation import scores

LABELS = {"prefill-uniform":"均匀预填充", "prefill-hot":"固定热点预填充",
          "prefill-local":"组内优先预填充", "decode-small":"小批解码",
          "prefill-rotating":"轮换热点预填充", "decode-burst":"突发解码"}


def change(ratio):
    return f'<b class="{"good" if ratio < 1 else "bad" if ratio > 1 else ""}">{ratio-1:+.2%}</b>'


def save_report(folder):
    def load(path):
        return json.loads((folder / path).read_text(encoding="utf8"))

    summary, val = load("summary.json"), load("validation.json")
    whole = summary.get("search") == "controller"
    trials = [load(p.relative_to(folder)) for p in sorted((folder/"trials").glob("*.json"))]
    best = summary["best_round"]
    dev = dict(baseline=trials[0]["observations"], winner=trials[best]["observations"],
               unpaced=load("unpaced.json"))
    rows, history = [], []
    for group, part in (("开发", dev), ("验证", val)):
        scores(part["winner"], part["unpaced"])
        for base, win, raw in zip(part["baseline"], part["winner"], part["unpaced"], strict=True):
            name = base["name"]
            a,b,c = (r["mean_ns"] for r in (base,win,raw))
            rows.append(f'<tr><td>{group}</td><td>{escape(LABELS.get(name,name))}</td>'
                        f'<td>{base["batches"]}</td><td>{c/1000:.3f}</td><td>{a/1000:.3f}</td>'
                        f'<td>{b/1000:.3f}</td><td>{change(b/a)}</td><td>{change(b/c)}</td></tr>')
    repeats = load("recheck.json") if (folder/"recheck.json").is_file() else {}
    for i,t in enumerate(trials):
        score = t["metrics"]["combined_score"]
        label = f"{score:.6f}" if t["metrics"]["valid"] else escape(t.get("rejection","无效"))
        if t.get("duplicate_of"):
            j = next(j for j,s in enumerate(trials[:i]) if s["candidate"] == t["duplicate_of"])
            label = f"与第 {j} 轮重复"
            if repeats.get(str(i), {}).get("identical"):
                label += "（复测一致）"
        if whole:
            params = (f'<td><a href="programs/{i:03d}.cpp">{escape(t["candidate"])}</a></td>'
                      f'<td>{t.get("build_seconds",0):.2f}</td><td>{t.get("simulation_seconds",0):.2f}</td>')
        else:
            params = "".join(f'<td>{t["parameters"][k]:g}</td>' for k in NAMES) if "parameters" in t else '<td colspan="6">—</td>'
        history.append(f'<tr class="{"selected" if i==best else ""}"><td>{i}{" ★" if i==best else ""}</td>'
                       f'{params}<td>{label}</td></tr>')

    extra = ""
    if (folder/"ablation.json").is_file():
        comparisons = load("ablation.json")
        extra = f"""<h2>刷新间隔的影响</h2><p>搜索结束后的本地补充实验，未参与选优。下表均与原始 IACC 比较。
        刷新间隔从 {trials[0]['parameters']['refresh_us']:g} μs 调至 {summary['parameters']['refresh_us']:g} μs，
        或保留原间隔并采用第 {best} 轮的其余五项参数。</p>
        <div><table><tr><th>修改内容</th><th>开发集耗时变化</th><th>验证集耗时变化</th></tr>"""
        for key,desc in (("refresh_only","只改刷新间隔"),("keep_refresh","只改其余五项")):
            run = comparisons[key]
            d = scores(run["rows"],dev["baseline"])
            v = scores(run["validation"],val["baseline"])
            extra += f'<tr><td>{desc}</td><td>{change(1/d["combined_score"])}</td><td>{change(1/v["combined_score"])}</td></tr>'
        extra += "</table></div>"

    def comparison(part, ref="baseline"):
        return change(geometric_mean(w["mean_ns"]/r["mean_ns"]
                                     for w,r in zip(part["winner"],part[ref],strict=True)))

    totals = dev["winner"] + val["winner"]
    model = escape(summary["model"])
    title = "拥塞控制算法进化" if whole else "IACC 参数进化"
    unit = "份有效新程序" if whole else "组有效新参数"
    columns = ("<th>完整 C++ 源码</th><th>编译（秒）</th><th>开发集仿真（秒）</th>" if whole else
               "<th>α</th><th>β</th><th>ρ</th><th>η</th><th>guard</th><th>refresh</th>")
    note = ("编译及仿真耗时为本机墙钟时间，不计入得分。每个候选独立决定首包额度、速率与刷新间隔。"
            if whole else "guard 和 refresh 的单位为 μs。")
    if whole and model=="offline":
        note += "本次使用预置候选测试整套程序替换，未调用云端模型。"
    html = f"""<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MoE 单层仿真 · IACC 与 ADRS</title>
<style>
*{{box-sizing:border-box}}body{{margin:0 auto;padding:3vw;max-width:1120px;background:#f4f7fa;color:#152c44;
font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}}
h1{{font-size:clamp(25px,4vw,36px);margin:6px 0}}h2{{font-size:21px;margin:32px 0 8px}}
p{{color:#485e72}}small{{color:#196595;letter-spacing:1px;font-weight:700}}
section{{display:flex;flex-wrap:wrap;gap:12px}}article,div{{border:1px solid #dce6ee;background:white;border-radius:10px}}
article{{padding:16px;flex:1 1 210px}}article b{{display:block;font-size:30px}}div{{overflow:auto}}
table{{width:100%;border-collapse:collapse;white-space:nowrap;text-align:right}}td,th{{padding:10px 13px;border-bottom:1px solid #e8eef2}}
th{{background:#203f5c;color:white;font-weight:500}}td:first-child,th:first-child{{text-align:left}}
.selected{{background:#d8edf9;font-weight:700}}.good{{color:#007454}}.bad{{color:#ae4321}}
</style>
<small>RSI-NETWORK　/　NS-3　/　{model}</small><h1>MoE 单层仿真 · {title}</h1>
<p>{summary["responses"]} 轮回复，{summary["valid_children"]} {unit}。按开发集最高分选取第 {best} 轮，同分保留较早结果。</p>
<section><article>开发集 · 相对原始 IACC{comparison(dev)}</article>
<article>验证集 · 相对原始 IACC{comparison(val)}</article>
<article>验证集 · 相对不限速发送{comparison(val,"unpaced")}</article></section>
<h2>各场景平均批次耗时（μs）</h2>
<p>从批次释放到专家计算与结果回传全部完成。变化率为所选策略相对各对照的耗时变化，负值代表更快。汇总时对各场景耗时比取等权几何平均。</p>
<div><table><tr><th>集合</th><th>负载</th><th>批次</th><th>不限速</th><th>原始 IACC</th><th>第 {best} 轮</th><th>较原始</th><th>较不限速</th></tr>
{''.join(rows)}</table></div>{extra}
<h2>每轮策略与开发集得分</h2><p>第 0 轮为原始 IACC。得分为各场景加速比的几何平均，越高越好。{note}</p>
<div><table><tr><th>轮次</th>{columns}<th>开发集得分</th></tr>
{''.join(history)}</table></div>
<h2>实验范围</h2><p>128 个 L0 节点，每 8 个全互连，8 个 L1 节点覆盖所有 L0，每端口 400 Gb/s。
固定 Top-2 路由，合成流量共 {sum(r['tokens'] for r in totals):,} 个词元，{sum(r['flows'] for r in totals):,} 条通信流。
选中策略完成了 {sum(r['acks'] for r in totals):,} 次模拟 ACK。</p>
<p>不限速发送在数据就绪时立即入队，仍受物理端口带宽和队列限制。IACC 首包需等待速率额度，回传请求最多合并等待 500 ns。
各场景只有一个随机种子。结果只覆盖该单层模型，无法据此推算完整推理耗时或生产网络表现。</p></html>"""
    (folder/"report.html").write_text(html, encoding="utf8")
