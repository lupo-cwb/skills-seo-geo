"""Gera relatorio.html: resumo visual do rastreio, com a identidade visual de
lucas-cassapula.com.br. Arquivo único, abre em qualquer navegador."""
from __future__ import annotations

import html
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

LIMITE_EXEMPLOS = 5

# Rótulos exibidos na tabela; o CSV mantém os nomes de coluna originais.
ROTULOS = {
    "url": "URL", "template": "Template", "status": "Status", "indexavel": "Indexável",
    "canonical_tipo": "Canonical", "titulo": "Título", "h1_quantidade": "H1",
    "palavras_corpo": "Palavras no corpo", "profundidade": "Profundidade",
    "links_internos_recebidos": "Links internos recebidos", "links_corpo_recebidos": "Links no corpo recebidos",
    "headings_em_pergunta": "Headings em pergunta", "dados_estruturados": "Dados estruturados",
    "data_visivel": "Data visível", "no_sitemap": "No sitemap", "orfa": "Órfã", "descoberta": "Descoberta",
}
COLUNAS = list(ROTULOS)


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""))


def _num(x: float) -> str:
    return f"{x:.0f}" if x == int(x) else f"{x:.1f}".replace(".", ",")


def _mediana(valores) -> str:
    v = [float(x) for x in valores if x not in ("", None)]
    return _num(statistics.median(v)) if v else "–"


def _pct(parte: int, total: int) -> str:
    return f"{100 * parte / total:.0f}%" if total else "–"


def _json_seguro(obj) -> str:
    """JSON que pode ir dentro de <script> sem fechar a tag."""
    return (json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _noindex(l: dict) -> bool:
    texto = (l.get("meta_robots", "") + "," + l.get("x_robots_tag", "")).lower().replace(";", ",")
    tokens = {t.strip().split(":")[-1].strip() for t in texto.split(",")}
    return "noindex" in tokens or "none" in tokens


def _achados(linhas: list[dict], recorte: bool) -> list[dict]:
    html200 = [l for l in linhas if str(l.get("status")) == "200" and "titulo" in l]
    indexaveis = [l for l in html200 if l.get("indexavel") == "sim"]
    r_nota = "Vale só para as URLs rastreadas (amostra)." if recorte else ""
    defs = [
        # (nome, denominador, nome do denominador, filtro, campo de exemplo, ressalva)
        ("Erros 5xx", linhas, "URLs rastreadas", lambda l: str(l.get("status", "")).startswith("5"), "status", ""),
        ("Erros 4xx", linhas, "URLs rastreadas", lambda l: str(l.get("status", "")).startswith("4"), "status", ""),
        ("Bloqueadas pelo robots.txt", linhas, "URLs rastreadas", lambda l: l.get("robots_permite") == "não", "robots_regra", ""),
        ("Redirecionamentos (3xx)", linhas, "URLs rastreadas", lambda l: str(l.get("status", "")).startswith("3"), "redireciona_para", ""),
        ("Com noindex", html200, "páginas HTML com status 200", _noindex, "meta_robots", ""),
        ("Canonical para outra URL", html200, "páginas HTML com status 200", lambda l: l.get("canonical_tipo") == "outra URL", "canonical", ""),
        ("Sem canonical", html200, "páginas HTML com status 200", lambda l: l.get("canonical_tipo") == "ausente", None, ""),
        ("Título vazio", indexaveis, "páginas indexáveis", lambda l: not l.get("titulo"), None, ""),
        ("Título duplicado", indexaveis, "páginas indexáveis", lambda l: l.get("titulo_duplicado") == "sim", "titulo", ""),
        ("Sem meta description", indexaveis, "páginas indexáveis", lambda l: not l.get("meta_description"), None, ""),
        ("Meta description duplicada", indexaveis, "páginas indexáveis", lambda l: l.get("meta_description_duplicado") == "sim", "meta_description", ""),
        ("Sem H1", indexaveis, "páginas indexáveis", lambda l: str(l.get("h1_quantidade")) == "0", None, ""),
        ("Mais de um H1", indexaveis, "páginas indexáveis", lambda l: int(l.get("h1_quantidade") or 0) > 1, "h1", ""),
        ("Órfãs (sem links internos recebidos)", indexaveis, "páginas indexáveis", lambda l: l.get("orfa") == "sim", None, r_nota),
        ("Profundidade maior que 3", indexaveis, "páginas indexáveis", lambda l: str(l.get("profundidade", "")).isdigit() and int(l["profundidade"]) > 3, "profundidade", r_nota),
        ("Fora do sitemap", indexaveis, "páginas indexáveis", lambda l: l.get("no_sitemap") == "não", None, ""),
        ("Sem data visível", indexaveis, "páginas indexáveis", lambda l: not l.get("data_visivel"), None, ""),
        ("Sem dados estruturados", indexaveis, "páginas indexáveis", lambda l: not l.get("dados_estruturados"), None, ""),
        ("Sem Open Graph", indexaveis, "páginas indexáveis", lambda l: l.get("open_graph") == "não", None, ""),
        ("Com imagens sem texto alternativo", indexaveis, "páginas indexáveis", lambda l: int(l.get("imagens_sem_alt") or 0) > 0, "imagens_sem_alt", ""),
        ("Título diferente após renderizar", html200, "páginas HTML com status 200", lambda l: l.get("render_titulo_difere") == "sim", None, ""),
        ("Canonical diferente após renderizar", html200, "páginas HTML com status 200", lambda l: l.get("render_canonical_difere") == "sim", None, ""),
        ("Meta robots diferente após renderizar", html200, "páginas HTML com status 200", lambda l: l.get("render_meta_robots_difere") == "sim", None, ""),
    ]
    pos = {id(l): i for i, l in enumerate(linhas)}
    saida = []
    for nome, base, nome_base, filtro, campo, ressalva in defs:
        if not base:
            continue
        casos = [l for l in base if filtro(l)]
        if not casos and nome.endswith("após renderizar"):
            continue
        saida.append({
            "nome": nome, "qtd": len(casos), "total": len(base), "base": nome_base, "ressalva": ressalva,
            "linhas": [pos[id(l)] for l in casos],
            "exemplos": [(l["url"], l.get(campo, "") if campo else "") for l in casos[:LIMITE_EXEMPLOS]],
        })
    com = sorted((a for a in saida if a["qtd"]), key=lambda a: -a["qtd"] / a["total"])
    return com + [a for a in saida if not a["qtd"]]


def _cartao_achado(i: int, a: dict) -> str:
    ex = "".join(
        f"<li><a href='{_e(u)}' target='_blank' rel='noopener'>{_e(u)}</a>"
        + (f" <span class='mono muted'>{_e(str(v)[:80])}</span>" if v != "" else "") + "</li>"
        for u, v in a["exemplos"])
    ressalva = f"<p class='ressalva'>{_e(a['ressalva'])}</p>" if a["ressalva"] else ""
    acoes = (f"<div class='acoes'><details><summary>Exemplos</summary><ul>{ex}</ul></details>"
             f"<button type='button' class='filtrar' data-a='{i}'>Ver na tabela</button></div>") if a["qtd"] else ""
    return (f"<div class='achado{' alerta' if a['qtd'] else ''}'><div class='achado-topo'><span>{_e(a['nome'])}</span>"
            f"<span class='mono'><b>{a['qtd']}</b> <span class='muted'>de {a['total']} {_e(a['base'])} · "
            f"{_pct(a['qtd'], a['total'])}</span></span></div>{ressalva}{acoes}</div>")


def gerar(linhas: list[dict], resumo: dict, urls_sitemap: dict, saida: Path) -> Path:
    amostra = bool(resumo.get("amostra"))
    rastreadas = {l["url"] for l in linhas}
    declaradas = set(urls_sitemap)
    html200 = [l for l in linhas if str(l.get("status")) == "200" and "titulo" in l]
    indexaveis = [l for l in html200 if l.get("indexavel") == "sim"]
    status = Counter()
    for l in linhas:
        s = str(l.get("status", ""))
        status["2xx" if s.startswith("2") else "3xx" if s.startswith("3") else "4xx" if s.startswith("4")
               else "5xx" if s.startswith("5") else "robots" if "robots" in s else "erro"] += 1
    total = len(linhas)
    cards = [
        ("URLs rastreadas", total, f"limite {resumo.get('max_urls')}" if resumo.get("max_urls") else ""),
        ("Status 2xx", status["2xx"], _pct(status["2xx"], total)),
        ("Redirecionamentos", status["3xx"], _pct(status["3xx"], total)),
        ("Erros 4xx / 5xx", status["4xx"] + status["5xx"], _pct(status["4xx"] + status["5xx"], total)),
        ("Bloqueadas pelo robots.txt", status["robots"], _pct(status["robots"], total)),
        ("Indexáveis (pelo rastreio)", len(indexaveis), f"{_pct(len(indexaveis), len(html200))} das páginas HTML 200"),
    ]

    achados = _achados(linhas, amostra)
    com = [a for a in achados if a["qtd"]]
    sem = [a for a in achados if not a["qtd"]]
    atencao = "".join(
        f"<li><button type='button' class='filtrar link' data-a='{achados.index(a)}'>{_e(a['nome'])}</button>"
        f" <span class='mono muted'>{a['qtd']} de {a['total']} · {_pct(a['qtd'], a['total'])}</span></li>"
        for a in com[:5])

    por_tpl = defaultdict(list)
    for l in linhas:
        por_tpl[l.get("template", "")].append(l)
    linhas_tpl = []
    for tpl, ls in sorted(por_tpl.items(), key=lambda kv: -len(kv[1])):
        h = [l for l in ls if str(l.get("status")) == "200" and "titulo" in l]
        idx = [l for l in h if l.get("indexavel") == "sim"]
        linhas_tpl.append(
            f"<tr><td><code>{_e(tpl)}</code></td><td class='n'>{len(ls)}</td><td class='n'>{len(idx)} ({_pct(len(idx), len(h))})</td>"
            f"<td class='n'>{_mediana(l.get('palavras_corpo') for l in h)}</td>"
            f"<td class='n'>{_mediana(l.get('profundidade') for l in h)}</td>"
            f"<td class='n'>{_mediana(l.get('links_internos_recebidos') for l in h)}</td>"
            f"<td class='n'>{_mediana(l.get('links_corpo_recebidos') for l in h)}</td></tr>")

    so_sitemap = len(declaradas - rastreadas)
    so_rastreio = len([l for l in indexaveis if l["url"] not in declaradas])
    ambos = len(declaradas & rastreadas)

    avisos = []
    if resumo.get("robots_txt_bloqueio_total"):
        avisos.append(f"O robots.txt respondeu {resumo.get('robots_txt_status')}. No padrão do Google, isso bloqueia o site inteiro; nenhuma página foi baixada.")
    if resumo.get("interrompido"):
        avisos.append(resumo["interrompido"])
    if resumo.get("limite_atingido"):
        avisos.append(f"Limite de {resumo.get('max_urls')} URLs atingido; {resumo.get('urls_pendentes_nao_rastreadas')} URLs encontradas ficaram sem rastrear.")
    if amostra:
        avisos.append("Profundidade, órfãs e links recebidos valem só para as URLs rastreadas.")

    tabela = [[l.get(c, "") for c in COLUNAS] for l in linhas]
    filtros_achado = {i: a["linhas"] for i, a in enumerate(achados) if a["qtd"]}

    doc = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Rastreio · {_e(resumo['inicio'])}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--background:#f8f8f5;--foreground:#111;--card:#fff;--muted:#f0f0ec;--muted-foreground:#5f5f59;--accent-blue:#1a56db;--accent-amber:#f5a623;--amber-fundo:rgba(245,166,35,.16);--border:#e0e0dc;--ok:#1d7a46;--radius:.25rem}}
@media (prefers-color-scheme:dark){{:root{{--background:#111113;--foreground:#ededea;--card:#1a1a1d;--muted:#222226;--muted-foreground:#a3a39d;--accent-blue:#6b9bff;--accent-amber:#f5b84a;--amber-fundo:rgba(245,184,74,.14);--border:#2e2e33;--ok:#5cc48a}}}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark;--background:#111113;--foreground:#ededea;--card:#1a1a1d;--muted:#222226;--muted-foreground:#a3a39d;--accent-blue:#6b9bff;--accent-amber:#f5b84a;--amber-fundo:rgba(245,184,74,.14);--border:#2e2e33;--ok:#5cc48a}}
*{{box-sizing:border-box;min-width:0}}body{{margin:0;background:var(--background);color:var(--foreground);font:15px/1.55 "IBM Plex Sans",system-ui,sans-serif;overflow-x:clip}}
.mono,code{{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:.85em}}.muted{{color:var(--muted-foreground)}}
main{{max-width:1180px;margin:0 auto;padding:36px 20px 80px}}
:focus-visible{{outline:2px solid var(--accent-blue);outline-offset:2px}}
.rotulo{{font-size:13px;color:var(--muted-foreground)}}
h1{{font-size:clamp(22px,4vw,30px);font-weight:600;margin:4px 0 8px;overflow-wrap:anywhere;line-height:1.15}}
h2{{font-size:19px;font-weight:600;margin:44px 0 12px;padding-bottom:8px;border-bottom:1px solid var(--border)}}
.selos{{display:flex;flex-wrap:wrap;gap:6px}}
.selo{{font-family:"JetBrains Mono",monospace;font-size:12px;padding:2px 8px;border:1px solid var(--border);border-radius:var(--radius)}}
.selo.amostra{{border-color:var(--accent-amber);background:var(--amber-fundo)}}
.avisos{{margin:14px 0 0;padding:10px 14px;border:1px solid var(--accent-amber);background:var(--amber-fundo);border-radius:var(--radius)}}.avisos p{{margin:2px 0}}
.topo{{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:16px;margin-top:22px;align-items:start}}
.cards{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:12px 14px}}
.card .n{{font-family:"JetBrains Mono",monospace;font-size:24px;font-weight:500}}.card .t{{font-size:13px;color:var(--muted-foreground)}}
.atencao{{background:var(--card);border:1px solid var(--border);border-left:3px solid var(--accent-amber);border-radius:var(--radius);padding:12px 16px}}
.atencao h3{{margin:0 0 6px;font-size:15px;font-weight:600}}.atencao ul{{margin:0;padding-left:18px}}.atencao li{{margin:3px 0}}
button{{font:inherit;color:inherit}}button.link{{background:none;border:0;padding:0;color:var(--accent-blue);text-decoration:underline;cursor:pointer;text-align:left}}
.scroll{{overflow-x:auto;border:1px solid var(--border);border-radius:var(--radius)}}
table{{width:100%;border-collapse:collapse;background:var(--card);font-size:13.5px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top}}td.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
th{{font-weight:500;background:var(--muted);white-space:nowrap}}th button{{background:none;border:0;padding:0;cursor:pointer;font-weight:500}}
th[aria-sort=ascending] button::after{{content:" ↑"}}th[aria-sort=descending] button::after{{content:" ↓"}}
.tabela-urls{{max-height:640px;overflow:auto;border:1px solid var(--border);border-radius:var(--radius)}}
.tabela-urls thead th{{position:sticky;top:0;z-index:2}}
.tabela-urls td:first-child,.tabela-urls th:first-child{{position:sticky;left:0;background:var(--card);z-index:1;min-width:260px;max-width:360px;overflow-wrap:anywhere;border-right:1px solid var(--border)}}
.tabela-urls th:first-child{{background:var(--muted);z-index:3}}.tabela-urls td{{white-space:nowrap}}.tabela-urls td:nth-child(6){{white-space:normal;min-width:220px}}.tabela-urls td:first-child{{white-space:normal;word-break:break-all}}
.sim{{color:var(--ok)}}.nao{{color:var(--accent-amber)}}
.achados{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(330px,100%),1fr));gap:10px}}
.achado{{background:var(--card);border:1px solid var(--border);border-left:3px solid var(--border);border-radius:var(--radius);padding:10px 14px}}
.achado.alerta{{border-left-color:var(--accent-amber)}}.achado-topo{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 12px}}
.ressalva{{margin:4px 0 0;font-size:12.5px;color:var(--muted-foreground)}}
.acoes{{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;margin-top:6px;font-size:13px}}
.acoes .filtrar{{background:none;border:0;padding:0;color:var(--accent-blue);cursor:pointer;text-decoration:underline}}
details{{font-size:13px}}summary{{cursor:pointer;color:var(--accent-blue)}}details ul{{margin:6px 0 0;padding-left:18px}}details li{{overflow-wrap:anywhere}}
details.zerados{{margin-top:12px}}details.zerados>summary{{font-size:14px}}details.zerados .achados{{margin-top:10px}}
a{{color:var(--accent-blue)}}.filtros{{display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap;align-items:center}}
.filtros label{{display:flex;flex-direction:column;font-size:12px;color:var(--muted-foreground);gap:2px}}.filtros label.cresce{{flex:1;min-width:220px}}
input,select{{font:inherit;font-size:15px;background:var(--card);color:var(--foreground);border:1px solid var(--border);border-radius:var(--radius);padding:7px 10px;min-height:38px}}
#limpar{{align-self:flex-end;min-height:38px;background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:0 12px;cursor:pointer}}
.universos{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}}
footer{{margin-top:56px;font-size:13px;color:var(--muted-foreground);border-top:1px solid var(--border);padding-top:14px;overflow-wrap:anywhere}}
@media(max-width:860px){{.topo{{grid-template-columns:1fr}}}}
@media(max-width:600px){{main{{padding:24px 14px 60px}}.cards{{grid-template-columns:repeat(2,minmax(0,1fr))}}.universos{{grid-template-columns:1fr}}.card .n{{font-size:21px}}}}
</style></head><body><main>
<div class="rotulo">Relatório de rastreio · seo-crawler</div>
<h1>{_e(resumo['inicio'])}</h1>
<div class="selos"><span class="selo{' amostra' if amostra else ''}">{'Amostra' if amostra else 'Rastreio completo'}</span><span class="selo">{_e(resumo['data'])}</span>
<span class="selo">renderização: {'sim' if resumo.get('renderizacao') else 'não'}</span><span class="selo">robots.txt: {_e(resumo.get('robots_txt_status'))}</span></div>
{('<div class="avisos">' + ''.join(f'<p>{_e(a)}</p>' for a in avisos) + '</div>') if avisos else ''}

<div class="topo">
<div class="cards">{''.join(f"<div class='card'><div class='n'>{n}</div><div class='t'>{_e(t)}{(' · ' + _e(p)) if p else ''}</div></div>" for t, n, p in cards)}</div>
<div class="atencao"><h3>Achados com ocorrência</h3>{('<ul>' + atencao + '</ul>') if atencao else '<p class="muted">Nenhum achado com ocorrência.</p>'}
<p class="ressalva">Ordenados pela proporção do denominador. A prioridade depende do contexto e do impacto.</p></div>
</div>

<h2>Achados</h2>
<p class="muted">Cada linha mostra o seu denominador. Um achado não é, sozinho, um problema: a prioridade depende do contexto e do impacto (veja a skill seo-auditoria-tecnica-priorizada).</p>
<div class="achados">{''.join(_cartao_achado(achados.index(a), a) for a in com)}</div>
{f'<details class="zerados"><summary>Verificados sem ocorrência ({len(sem)})</summary><div class="achados">' + ''.join(_cartao_achado(achados.index(a), a) for a in sem) + '</div></details>' if sem else ''}

<h2>Universos de URLs</h2>
<p class="muted">Rastreáveis (encontradas pelo rastreio) × declaradas (presentes nos sitemaps). Indexação e impressões vêm do painel do buscador e não entram aqui.</p>
<div class="universos">
<div class="card"><div class="n">{ambos}</div><div class="t">No sitemap e rastreadas · de {len(declaradas)} declaradas</div></div>
<div class="card"><div class="n">{so_sitemap}</div><div class="t">Só no sitemap (não rastreadas) · de {len(declaradas)} declaradas</div></div>
<div class="card"><div class="n">{so_rastreio}</div><div class="t">Indexáveis fora do sitemap · de {len(indexaveis)} indexáveis</div></div></div>

<h2>Por template</h2>
<div class="scroll"><table><thead><tr><th>Template</th><th>URLs</th><th>Indexáveis</th><th>Palavras no corpo (mediana)</th><th>Profundidade (mediana)</th><th>Links internos recebidos (mediana)</th><th>Links no corpo recebidos (mediana)</th></tr></thead>
<tbody>{''.join(linhas_tpl)}</tbody></table></div>

<h2 id="urls">Todas as URLs</h2>
<div class="filtros">
<label class="cresce">Buscar<input id="busca" type="search" placeholder="URL, título…"></label>
<label>Template<select id="ftpl"><option value="">Todos</option>{''.join(f"<option>{_e(t)}</option>" for t in sorted(por_tpl))}</select></label>
<label>Indexável<select id="fidx"><option value="">Todas</option><option>sim</option><option>não</option></select></label>
<label>Achado<select id="fach"><option value="">Todos</option>{''.join(f"<option value='{i}'>{_e(achados[i]['nome'])} ({achados[i]['qtd']})</option>" for i in filtros_achado)}</select></label>
<button type="button" id="limpar">Limpar</button></div>
<div class="tabela-urls"><table id="t"><thead><tr>{''.join(f'<th data-i="{i}" aria-sort="none"><button type="button">{_e(ROTULOS[c])}</button></th>' for i, c in enumerate(COLUNAS))}</tr></thead><tbody></tbody></table></div>
<p class="muted mono" id="contagem" aria-live="polite"></p>

<footer>Gerado pelo seo-crawler {_e(resumo.get('versao'))} · user agent <span class="mono">{_e(resumo.get('user_agent'))}</span><br>
Arquivos completos: urls.csv, links.csv, sitemap_urls.csv e resumo.json · <a href="https://lucas-cassapula.com.br/ferramentas/skills-seo-geo">Skills de SEO e GEO</a> · Lucas Cassapula</footer>
</main>
<script>
{{
const D={_json_seguro(tabela)};
const F={_json_seguro({str(k): v for k, v in filtros_achado.items()})};
const $=id=>document.getElementById(id);
const tb=document.querySelector('#t tbody'),busca=$('busca'),ftpl=$('ftpl'),fidx=$('fidx'),fach=$('fach');
const ths=[...document.querySelectorAll('#t th')];
let ord=null,asc=true;
const esc=s=>String(s).replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[c]);
const cel=(v,i)=>{{if(i===0)return `<td><a href="${{esc(v)}}" target="_blank" rel="noopener">${{esc(v)}}</a></td>`;
const c=v==='sim'?' class="sim"':v==='não'?' class="nao"':(v!==''&&!isNaN(v)?' class="n"':'');return `<td${{c}}>${{esc(v)}}</td>`}};
function desenha(){{
const q=busca.value.toLowerCase(),sel=fach.value?new Set(F[fach.value]):null;
let r=D.map((l,i)=>[l,i]).filter(([l,i])=>(!q||l.join(' ').toLowerCase().includes(q))&&(!ftpl.value||l[1]===ftpl.value)&&(!fidx.value||l[3]===fidx.value)&&(!sel||sel.has(i))).map(([l])=>l);
if(ord!==null)r.sort((a,b)=>{{const x=a[ord],y=b[ord],nx=parseFloat(x),ny=parseFloat(y);const c=(!isNaN(nx)&&!isNaN(ny))?nx-ny:String(x).localeCompare(String(y),'pt-BR');return asc?c:-c}});
tb.innerHTML=r.slice(0,2000).map(l=>'<tr>'+l.map(cel).join('')+'</tr>').join('');
$('contagem').textContent=r.length+' de '+D.length+' URLs'+(r.length>2000?' (mostrando 2000; use o urls.csv para o total)':'');}}
ths.forEach(th=>th.querySelector('button').addEventListener('click',()=>{{const i=+th.dataset.i;asc=ord===i?!asc:true;ord=i;
ths.forEach(t=>t.setAttribute('aria-sort','none'));th.setAttribute('aria-sort',asc?'ascending':'descending');desenha()}}));
[busca,ftpl,fidx,fach].forEach(e=>e.addEventListener('input',desenha));
$('limpar').addEventListener('click',()=>{{busca.value=ftpl.value=fidx.value=fach.value='';desenha()}});
document.querySelectorAll('.filtrar').forEach(b=>b.addEventListener('click',()=>{{busca.value=ftpl.value=fidx.value='';fach.value=b.dataset.a;desenha();$('urls').scrollIntoView({{behavior:'smooth'}})}}));
desenha();
}}
</script></body></html>"""
    destino = saida / "relatorio.html"
    destino.write_text(doc, encoding="utf-8")
    return destino
