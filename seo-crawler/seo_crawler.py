#!/usr/bin/env python3
"""seo-crawler: rastreador de site opcional que gera os insumos de rastreio
usados pelas skills de SEO e GEO (lucas-cassapula.com.br/ferramentas/skills-seo-geo).

Uso básico:
    python seo_crawler.py https://www.exemplo.com.br --max-urls 500

Veja o README.md para todas as opções.
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sys
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover
    sys.exit("Instale as dependências: pip install -r requirements.txt")

VERSAO = "0.2.0"
UA_PADRAO = f"seo-crawler/{VERSAO} (+https://lucas-cassapula.com.br/ferramentas/skills-seo-geo)"
EXT_IGNORADAS = re.compile(
    r"\.(jpe?g|png|gif|webp|avif|svg|ico|pdf|zip|gz|rar|mp4|mp3|webm|avi|mov|"
    r"css|js|json|xml|txt|woff2?|ttf|eot|docx?|xlsx?|pptx?)$", re.I)
PERGUNTA_PT = re.compile(
    r"(\?\s*$)|^(como|o que|qual|quais|quando|onde|por que|porque|quem|quanto|quantos|"
    r"quantas|vale a pena|é possível)\b", re.I)
PERGUNTA_EN = re.compile(
    r"(\?\s*$)|^(how|what|which|when|where|why|who|can|should|is|are|does)\b", re.I)
SEGURO_CAMINHO = "/%:@!$&'()*+,;=-._~"
MAX_5XX_SEGUIDOS = 5
MAX_ATRASO = 30.0


# ---------------------------------------------------------------- URLs

def normalizar(url: str) -> str:
    """Normaliza para cruzar bases sem mudar a URL que o servidor recebe:
    remove o fragmento, põe o host em minúsculas, tira a porta padrão e
    codifica só os caracteres que não podem aparecer crus (espaço, acento).
    Sequências %XX existentes, como %2F, são mantidas."""
    p = urlsplit(url.strip())
    esquema = p.scheme.lower()
    host = (p.hostname or "").lower()
    if p.port and not ((esquema == "http" and p.port == 80) or (esquema == "https" and p.port == 443)):
        host = f"{host}:{p.port}"
    caminho = quote(p.path, safe=SEGURO_CAMINHO) or "/"
    consulta = quote(p.query, safe=SEGURO_CAMINHO + "?/")
    return urlunsplit((esquema, host, caminho, consulta, ""))


def mesmo_site(url: str, hosts: set[str]) -> bool:
    return (urlsplit(url).hostname or "").lower() in hosts


# ---------------------------------------------------------------- robots.txt

@dataclass
class Robots:
    """Interpretação no padrão do Google: curingas * e $, a regra mais longa
    vence e, em empate, allow vence; grupo do user agent mais específico.
    robots.txt com 4xx: tudo permitido. Com 5xx, 429 ou falha de conexão:
    tudo bloqueado, e o rastreio não baixa nenhuma página."""
    grupos: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    sitemaps: list[str] = field(default_factory=list)
    status: int | str | None = None
    bloqueio_total: bool = False

    @classmethod
    def carregar(cls, sessao, base: str, timeout: float) -> "Robots":
        r = cls()
        try:
            resp = sessao.get(urljoin(base, "/robots.txt"), timeout=timeout)
            r.status = resp.status_code
        except requests.RequestException as e:
            r.status, r.bloqueio_total = f"erro: {type(e).__name__}", True
            return r
        if resp.status_code >= 500 or resp.status_code == 429:
            r.bloqueio_total = True
            return r
        if resp.status_code != 200:
            return r
        agentes: list[str] = []
        ultimo_era_agente = False
        for linha in resp.text.splitlines():
            linha = linha.split("#", 1)[0].strip()
            if ":" not in linha:
                continue
            chave, valor = (s.strip() for s in linha.split(":", 1))
            chave = chave.lower()
            if chave == "user-agent":
                if not ultimo_era_agente:
                    agentes = []
                agentes.append(valor.lower())
                r.grupos.setdefault(valor.lower(), [])
                ultimo_era_agente = True
            elif chave in ("allow", "disallow"):
                ultimo_era_agente = False
                for a in agentes:
                    r.grupos[a].append((chave, quote(valor, safe=SEGURO_CAMINHO + "?*")))
            elif chave == "sitemap":
                r.sitemaps.append(valor)
            else:
                ultimo_era_agente = False
        return r

    def _regras(self, ua: str) -> list[tuple[str, str]]:
        # compara só o token de produto do user agent (ex.: "googlebot", "seo-crawler")
        token = ua.split("/", 1)[0].split()[0].lower() if ua.strip() else ""
        melhor = None
        for nome in self.grupos:
            if nome != "*" and nome and nome in token and (melhor is None or len(nome) > len(melhor)):
                melhor = nome
        return self.grupos.get(melhor or "*", [])

    @staticmethod
    def _casa(padrao: str, caminho: str) -> bool:
        if not padrao:
            return False
        rx = re.escape(padrao).replace(r"\*", ".*")
        if rx.endswith(r"\$"):
            rx = rx[:-2] + "$"
        return re.match(rx, caminho) is not None

    def permite(self, url: str, ua: str) -> tuple[bool, str]:
        if self.bloqueio_total:
            return False, f"robots.txt indisponível ({self.status}): tudo bloqueado"
        p = urlsplit(url)
        caminho = (p.path or "/") + (f"?{p.query}" if p.query else "")
        vencedora = ("allow", "")
        for tipo, padrao in self._regras(ua):
            if self._casa(padrao, caminho):
                if len(padrao) > len(vencedora[1]) or (
                        len(padrao) == len(vencedora[1]) and tipo == "allow"):
                    vencedora = (tipo, padrao)
        return vencedora[0] == "allow", (f"{vencedora[0]}: {vencedora[1]}" if vencedora[1] else "")


# ---------------------------------------------------------------- sitemaps

def ler_sitemaps(sessao, inicio: list[str], hosts: set[str], timeout: float, limite: int, log) -> dict[str, str]:
    """Lê sitemaps e índices de forma recursiva, só dos hosts do site.
    Retorna {url: arquivo_sitemap}."""
    vistos, fila, urls = set(), list(inicio), {}
    while fila and len(urls) < limite:
        sm = fila.pop(0)
        if sm in vistos or not mesmo_site(sm, hosts):
            continue
        vistos.add(sm)
        try:
            resp = sessao.get(sm, timeout=timeout)
            if resp.status_code != 200:
                log(f"  sitemap {sm} -> {resp.status_code}")
                continue
            conteudo = resp.content
            if conteudo[:2] == b"\x1f\x8b":  # decide pelo conteúdo, não pela extensão
                conteudo = zlib.decompress(conteudo, 16 + zlib.MAX_WBITS)
            sopa = BeautifulSoup(conteudo, "xml")
        except Exception as e:  # noqa: BLE001
            log(f"  sitemap {sm} falhou: {e}")
            continue
        for loc in sopa.select("sitemap > loc"):
            fila.append(loc.get_text(strip=True))
        for loc in sopa.select("url > loc"):
            u = normalizar(loc.get_text(strip=True))
            if mesmo_site(u, hosts):
                urls.setdefault(u, sm)
    return urls


# ---------------------------------------------------------------- extração

def tipos_dados_estruturados(sopa) -> list[str]:
    tipos: list[str] = []

    def coletar(obj):
        if isinstance(obj, dict):
            t = obj.get("@type")
            if t:
                tipos.extend(t if isinstance(t, list) else [t])
            for v in obj.values():
                coletar(v)
        elif isinstance(obj, list):
            for v in obj:
                coletar(v)

    for s in sopa.find_all("script", type="application/ld+json"):
        try:
            coletar(json.loads(s.string or ""))
        except (json.JSONDecodeError, TypeError):
            tipos.append("JSON-LD inválido")
    for el in sopa.find_all(attrs={"itemtype": True}):
        tipos.append(el["itemtype"].rstrip("/").rsplit("/", 1)[-1])
    return sorted(set(map(str, tipos)))


def data_visivel(sopa) -> str:
    """Data de publicação ou atualização declarada na página."""
    for prop in ("article:modified_time", "article:published_time", "og:updated_time"):
        m = sopa.find("meta", attrs={"property": prop})
        if m and m.get("content"):
            return m["content"][:10]
    for s in sopa.find_all("script", type="application/ld+json"):
        m = re.search(r'"date(Modified|Published)"\s*:\s*"([^"]{10})', s.string or "")
        if m:
            return m.group(2)
    t = sopa.find("time", attrs={"datetime": True})
    return t["datetime"][:10] if t else ""


def area_corpo(sopa):
    """Conteúdo principal, sem menu, cabeçalho, rodapé e barra lateral."""
    corpo = sopa.find("main") or sopa.find("article") or sopa.body or sopa
    copia = BeautifulSoup(str(corpo), "lxml")
    for tag in copia.find_all(["nav", "header", "footer", "aside", "script", "style", "noscript", "form"]):
        tag.decompose()
    return copia


def extrair(html: str | bytes, url: str, hosts: set[str], codificacao: str | None = None) -> dict:
    sopa = BeautifulSoup(html, "lxml", from_encoding=codificacao) if isinstance(html, bytes) \
        else BeautifulSoup(html, "lxml")

    def metas(*nomes):
        rx = re.compile("^(" + "|".join(nomes) + ")$", re.I)
        return [(m.get("content") or "").strip() for m in sopa.find_all("meta", attrs={"name": rx})]

    def prop(nome):
        m = sopa.find("meta", attrs={"property": nome})
        return (m.get("content") or "").strip() if m else ""

    titulo = sopa.title.get_text(" ", strip=True) if sopa.title else ""
    descricao = (metas("description") or [""])[0]
    can = sopa.find("link", rel=lambda v: v and "canonical" in v)
    canonical = normalizar(urljoin(url, can["href"])) if can and can.get("href") else ""
    html_tag = sopa.find("html")
    idioma = html_tag.get("lang", "") if html_tag else ""
    pergunta = PERGUNTA_EN if idioma.lower().startswith("en") else PERGUNTA_PT
    h1s = [h.get_text(" ", strip=True) for h in sopa.find_all("h1")]
    headings = [h.get_text(" ", strip=True) for h in sopa.find_all(["h2", "h3"])]
    links_todos, links_corpo = set(), set()
    for a in sopa.find_all("a", href=True):
        destino = normalizar(urljoin(url, a["href"]))
        if destino.startswith("http") and mesmo_site(destino, hosts):
            links_todos.add(destino)
    corpo = area_corpo(sopa)
    for a in corpo.find_all("a", href=True):
        destino = normalizar(urljoin(url, a["href"]))
        if destino.startswith("http") and mesmo_site(destino, hosts):
            links_corpo.add(destino)
    palavras = len(corpo.get_text(" ", strip=True).split())
    estrutura = len(corpo.find_all(["h2", "h3", "h4", "h5", "h6", "ul", "ol", "table"]))
    imagens = sopa.find_all("img")
    return {
        "titulo": titulo,
        "titulo_caracteres": len(titulo),
        "meta_description": descricao,
        "meta_description_caracteres": len(descricao),
        "meta_robots": ", ".join(c for c in metas("robots", "googlebot") if c),
        "canonical": canonical,
        "h1": " | ".join(h1s),
        "h1_quantidade": len(h1s),
        "headings_h2_h3": len(headings),
        "headings_em_pergunta": sum(1 for h in headings if pergunta.search(h)),
        "idioma": idioma,
        "palavras_corpo": palavras,
        "headings_listas_tabelas_por_mil_palavras": round(1000 * estrutura / palavras, 1) if palavras else "",
        "links_internos_saida": len(links_todos),
        "links_corpo_saida": len(links_corpo),
        "dados_estruturados": ", ".join(tipos_dados_estruturados(sopa)),
        "data_visivel": data_visivel(sopa),
        "open_graph": "sim" if prop("og:title") and prop("og:image") else "não",
        "twitter_card": (metas("twitter:card") or [""])[0],
        "hreflang": len(sopa.find_all("link", rel=lambda v: v and "alternate" in v, hreflang=True)),
        "imagens": len(imagens),
        "imagens_sem_alt": sum(1 for i in imagens if not (i.get("alt") or "").strip()),
        "_links": links_todos,
        "_links_corpo": links_corpo,
    }


def bloqueia_indexacao(diretivas: str) -> bool:
    tokens = {t.strip().split(":")[-1].strip() for t in diretivas.lower().replace(";", ",").split(",")}
    return "noindex" in tokens or "none" in tokens


# ---------------------------------------------------------------- renderização

class Renderizador:
    """Renderiza com navegador headless (Playwright) para comparar HTML cru × renderizado."""

    def __init__(self, ua: str, timeout: float, executavel: str | None):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            sys.exit("Para --renderizar, instale: pip install playwright && playwright install chromium")
        self._pw = sync_playwright().start()
        args = {"headless": True}
        if executavel:
            args["executable_path"] = executavel
        self._nav = self._pw.chromium.launch(**args)
        self._ctx = self._nav.new_context(user_agent=ua)
        self._timeout = timeout * 1000

    def html(self, url: str) -> str:
        pagina = self._ctx.new_page()
        try:
            pagina.goto(url, wait_until="networkidle", timeout=self._timeout)
            return pagina.content()
        finally:
            pagina.close()

    def fechar(self):
        self._ctx.close()
        self._nav.close()
        self._pw.stop()


# ---------------------------------------------------------------- rastreio

def template_de(url: str, padroes: list[tuple[str, re.Pattern]]) -> str:
    caminho = urlsplit(url).path
    for nome, rx in padroes:
        if rx.search(caminho):
            return nome
    partes = [p for p in caminho.split("/") if p]
    return f"/{partes[0]}/" if len(partes) > 1 else ("home" if not partes else "raiz")


def _retry_after(resp) -> float:
    try:
        return min(float(resp.headers.get("Retry-After", "")), 60.0)
    except ValueError:
        return 0.0


def rastrear(args) -> None:
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    log = (lambda m: None) if args.silencioso else (lambda m: print(m, file=sys.stderr))

    inicio = normalizar(args.url if "://" in args.url else f"https://{args.url}")
    base = f"{urlsplit(inicio).scheme}://{urlsplit(inicio).netloc}"
    hosts = {urlsplit(inicio).hostname} | {h.lower() for h in args.host_extra}

    sessao = requests.Session()
    sessao.headers.update({"User-Agent": args.user_agent, "Accept-Language": args.idioma})

    robots = Robots.carregar(sessao, base, args.timeout)
    log(f"robots.txt: status {robots.status}, {len(robots.sitemaps)} sitemap(s) declarado(s)")
    if robots.bloqueio_total:
        log("  robots.txt indisponível (5xx, 429 ou falha de conexão): no padrão do Google, "
            "tudo fica bloqueado. Nenhuma página será baixada.")
    ua_teste = args.robots_ua or args.user_agent

    urls_sitemap: dict[str, str] = {}
    if not args.sem_sitemap:
        candidatos = robots.sitemaps or [urljoin(base, "/sitemap.xml")]
        urls_sitemap = ler_sitemaps(sessao, candidatos, hosts, args.timeout, args.max_sitemap, log)
        log(f"sitemaps: {len(urls_sitemap)} URLs declaradas")

    total_estimado = min(args.max_urls, max(len(urls_sitemap), 1))
    seg = total_estimado * (args.atraso * (2 if args.renderizar else 1) + 0.3)
    log(f"Plano: {len(urls_sitemap)} URLs no sitemap · limite {args.max_urls} · "
        f"{args.atraso:g}s entre requisições · renderização {'sim' if args.renderizar else 'não'} · "
        f"tempo estimado ~{max(1, round(seg / 60))} min")
    if len(urls_sitemap) > args.max_urls and not args.amostra_por_template:
        log(f"  O sitemap tem mais URLs que o limite: o resultado será amostra. Para rastreio completo, "
            f"use --max-urls acima de {len(urls_sitemap)}, ou use --amostra-por-template.")

    padroes = []
    for p in args.template:
        nome, _, rx = p.partition("=")
        padroes.append((nome, re.compile(rx)))

    # Fase 1: busca em largura só por links a partir da URL inicial (dá a profundidade real).
    # Fase 2: URLs que só aparecem no sitemap, sem profundidade.
    fila = collections.deque([inicio])
    enfileiradas = {inicio}
    descoberta: dict[str, str] = {inicio: "link"}
    fase_sitemap = False
    profundidade: dict[str, int] = {inicio: 0}
    cota: collections.Counter = collections.Counter()
    recebidos: collections.Counter = collections.Counter()
    recebidos_corpo: collections.Counter = collections.Counter()
    recebidos_indexaveis: collections.Counter = collections.Counter()
    linhas: list[dict] = []
    arestas: list[tuple[str, str, str]] = []
    atraso = args.atraso
    erros_5xx_seguidos = 0
    interrompido = ""
    rend = Renderizador(args.user_agent, args.timeout, args.navegador) if args.renderizar else None

    def pausa():
        time.sleep(atraso)

    try:
        while len(linhas) < args.max_urls:
            if not fila:
                if fase_sitemap or not urls_sitemap:
                    break
                fase_sitemap = True
                for u in urls_sitemap:
                    if u not in enfileiradas:
                        enfileiradas.add(u)
                        descoberta[u] = "sitemap"
                        fila.append(u)
                log(f"  fase 2: {len(fila)} URLs só do sitemap")
                continue
            url = fila.popleft()
            if EXT_IGNORADAS.search(urlsplit(url).path):
                continue
            if any(re.search(x, url) for x in args.excluir):
                continue
            tpl = template_de(url, padroes)
            if args.amostra_por_template and cota[tpl] >= args.amostra_por_template:
                continue
            permitido, regra = robots.permite(url, ua_teste)
            linha = {
                "url": url, "template": tpl, "descoberta": descoberta.get(url, "link"),
                "profundidade": "",
                "no_sitemap": "sim" if url in urls_sitemap else "não",
                "sitemap_arquivo": urls_sitemap.get(url, ""),
                "robots_permite": "sim" if permitido else "não",
                "robots_regra": regra,
            }
            if not permitido and not (args.ignorar_robots and not robots.bloqueio_total):
                linha["status"] = "bloqueado pelo robots.txt"
                linhas.append(linha)
                continue

            pausa()
            t0 = time.time()
            try:
                resp = sessao.get(url, timeout=args.timeout, allow_redirects=False)
                if resp.status_code in (429, 503) and _retry_after(resp):
                    log(f"  {resp.status_code} em {url}: aguardando {_retry_after(resp):.0f}s (Retry-After)")
                    time.sleep(_retry_after(resp))
                    t0 = time.time()
                    resp = sessao.get(url, timeout=args.timeout, allow_redirects=False)
            except requests.RequestException as e:
                linha["status"] = f"erro: {type(e).__name__}"
                linhas.append(linha)
                continue

            if resp.status_code == 429 or resp.status_code >= 500:
                atraso = min(max(atraso, 0.5) * 2, MAX_ATRASO)
                erros_5xx_seguidos += resp.status_code >= 500
                if erros_5xx_seguidos >= MAX_5XX_SEGUIDOS:
                    interrompido = (f"Rastreio interrompido após {MAX_5XX_SEGUIDOS} erros 5xx seguidos, "
                                    "para não sobrecarregar o servidor.")
                    log("  " + interrompido)
            else:
                erros_5xx_seguidos = 0
                atraso = max(args.atraso, atraso / 2)

            linha["status"] = resp.status_code
            linha["tempo_resposta_ms"] = int((time.time() - t0) * 1000)
            linha["x_robots_tag"] = resp.headers.get("X-Robots-Tag", "")
            linha["content_type"] = resp.headers.get("Content-Type", "").split(";")[0]

            if 300 <= resp.status_code < 400:
                destino = normalizar(urljoin(url, resp.headers.get("Location", "")))
                linha["redireciona_para"] = destino
                if mesmo_site(destino, hosts) and destino not in enfileiradas:
                    enfileiradas.add(destino)
                    descoberta[destino] = descoberta.get(url, "link")
                    if url in profundidade:
                        profundidade.setdefault(destino, profundidade[url])
                    fila.append(destino)
                linhas.append(linha)
                if interrompido:
                    break
                continue
            if resp.status_code != 200 or "html" not in linha["content_type"]:
                linhas.append(linha)
                if interrompido:
                    break
                continue

            cota[tpl] += 1
            charset_no_cabecalho = "charset=" in resp.headers.get("Content-Type", "").lower()
            dados = extrair(resp.content, url, hosts, resp.encoding if charset_no_cabecalho else None)
            links, links_corpo = dados.pop("_links"), dados.pop("_links_corpo")
            linha.update(dados)

            if rend:
                try:
                    pausa()
                    r = extrair(rend.html(url), url, hosts)
                    linha["render_palavras_corpo"] = r["palavras_corpo"]
                    linha["render_links_internos_saida"] = r["links_internos_saida"]
                    linha["render_titulo_difere"] = "sim" if r["titulo"] != dados["titulo"] else "não"
                    linha["render_canonical_difere"] = "sim" if r["canonical"] != dados["canonical"] else "não"
                    linha["render_meta_robots_difere"] = "sim" if r["meta_robots"] != dados["meta_robots"] else "não"
                    linha["render_dados_estruturados"] = r["dados_estruturados"]
                    links |= r["_links"]
                except Exception as e:  # noqa: BLE001
                    linha["render_erro"] = type(e).__name__

            indexavel = (not bloqueia_indexacao(dados["meta_robots"] + "," + linha["x_robots_tag"])
                         and (not dados["canonical"] or dados["canonical"] == url))
            linha["indexavel"] = "sim" if indexavel else "não"
            linha["canonical_tipo"] = (
                "ausente" if not dados["canonical"] else
                "autorreferente" if dados["canonical"] == url else "outra URL")
            linhas.append(linha)

            p_atual = profundidade.get(url)
            for destino in links:
                recebidos[destino] += 1
                if destino in links_corpo:
                    recebidos_corpo[destino] += 1
                if indexavel:
                    recebidos_indexaveis[destino] += 1
                arestas.append((url, destino, "corpo" if destino in links_corpo else "template"))
                # só a fase 1 (busca em largura) define profundidade
                if p_atual is not None and not fase_sitemap and destino not in profundidade:
                    profundidade[destino] = p_atual + 1
                if destino not in enfileiradas:
                    enfileiradas.add(destino)
                    descoberta[destino] = "link" if not fase_sitemap else "link a partir do sitemap"
                    fila.append(destino)
            if len(linhas) % 25 == 0:
                log(f"  {len(linhas)} URLs rastreadas, {len(fila)} na fila")
    finally:
        if rend:
            rend.fechar()

    rastreadas = {l["url"] for l in linhas}
    pendentes = len(fila) + (0 if fase_sitemap else len([u for u in urls_sitemap if u not in enfileiradas]))
    limite_atingido = len(linhas) >= args.max_urls and pendentes > 0
    for l in linhas:
        l["profundidade"] = profundidade.get(l["url"], "")
        l["links_internos_recebidos"] = recebidos.get(l["url"], 0)
        l["links_corpo_recebidos"] = recebidos_corpo.get(l["url"], 0)
        l["links_recebidos_de_indexaveis"] = recebidos_indexaveis.get(l["url"], 0)
        l["orfa"] = "sim" if l["url"] != inicio and l["links_internos_recebidos"] == 0 else "não"

    # títulos e descriptions duplicados: medidos entre as páginas indexáveis
    indexaveis = [l for l in linhas if l.get("indexavel") == "sim"]
    for campo in ("titulo", "meta_description"):
        cont = collections.Counter(l.get(campo) for l in indexaveis if l.get(campo))
        for l in linhas:
            l[f"{campo}_duplicado"] = ("sim" if l.get("indexavel") == "sim" and l.get(campo)
                                       and cont[l[campo]] > 1 else "não")

    colunas: list[str] = []
    for l in linhas:
        for k in l:
            if k not in colunas:
                colunas.append(k)
    with open(saida / "urls.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=colunas)
        w.writeheader()
        w.writerows(linhas)
    with open(saida / "links.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["origem", "destino", "local"])
        w.writerows(arestas)
    with open(saida / "sitemap_urls.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["url", "sitemap_arquivo", "rastreada"])
        for u, sm in urls_sitemap.items():
            w.writerow([u, sm, "sim" if u in rastreadas else "não"])

    status = collections.Counter(str(l.get("status")) for l in linhas)
    amostra = bool(args.amostra_por_template) or limite_atingido or bool(interrompido)
    resumo = {
        "versao": VERSAO, "inicio": inicio, "data": time.strftime("%Y-%m-%d %H:%M"),
        "user_agent": args.user_agent, "robots_txt_status": robots.status,
        "robots_txt_bloqueio_total": robots.bloqueio_total,
        "urls_rastreadas": len(linhas), "max_urls": args.max_urls,
        "limite_atingido": limite_atingido, "urls_pendentes_nao_rastreadas": pendentes,
        "urls_no_sitemap": len(urls_sitemap),
        "fase_sitemap_executada": fase_sitemap,
        "status": dict(status),
        "por_template": dict(collections.Counter(l["template"] for l in linhas)),
        "renderizacao": bool(args.renderizar),
        "amostra_por_template": args.amostra_por_template or None,
        "interrompido": interrompido or None,
        "amostra": amostra,
        "observacao": ("Amostra: os resultados não cobrem todas as URLs do site. Profundidade, "
                       "órfãs e links recebidos valem só para as URLs rastreadas."
                       if amostra else "Rastreio completo dentro do escopo configurado."),
    }
    (saida / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8")
    if not args.sem_relatorio:
        from relatorio import gerar
        gerar(linhas, resumo, urls_sitemap, saida)
    log(f"Concluído: {len(linhas)} URLs. Arquivos em {saida.resolve()}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Rastreador de site para as skills de SEO e GEO.")
    ap.add_argument("url", help="URL inicial, normalmente a home")
    ap.add_argument("--max-urls", type=int, default=500, help="limite de URLs rastreadas (padrão 500)")
    ap.add_argument("--atraso", type=float, default=1.0, help="segundos entre requisições (padrão 1.0)")
    ap.add_argument("--timeout", type=float, default=20.0, help="segundos de espera por resposta (padrão 20)")
    ap.add_argument("--saida", default="rastreio", help="pasta de saída (padrão ./rastreio)")
    ap.add_argument("--renderizar", action="store_true", help="também renderiza JavaScript (Playwright)")
    ap.add_argument("--navegador", help="caminho do executável do Chromium, se não for o padrão do Playwright")
    ap.add_argument("--amostra-por-template", type=int, default=0,
                    help="máximo de páginas HTML 200 por template (amostra estratificada)")
    ap.add_argument("--template", action="append", default=[], metavar="NOME=REGEX",
                    help="padrão de URL de um template, ex.: produto=/p/  (pode repetir)")
    ap.add_argument("--excluir", action="append", default=[], metavar="REGEX", help="não rastrear URLs que casem")
    ap.add_argument("--host-extra", action="append", default=[], help="outro host tratado como interno")
    ap.add_argument("--sem-sitemap", action="store_true", help="não ler sitemaps")
    ap.add_argument("--max-sitemap", type=int, default=50000, help="limite de URLs lidas dos sitemaps")
    ap.add_argument("--user-agent", default=UA_PADRAO, help="user agent enviado nas requisições")
    ap.add_argument("--robots-ua", help="user agent usado para testar o robots.txt (ex.: Googlebot)")
    ap.add_argument("--ignorar-robots", action="store_true",
                    help="rastreia URLs bloqueadas (só em site próprio, com autorização)")
    ap.add_argument("--idioma", default="pt-BR,pt;q=0.9")
    ap.add_argument("--sem-relatorio", action="store_true", help="não gera o relatorio.html")
    ap.add_argument("--silencioso", action="store_true")
    rastrear(ap.parse_args(argv))


if __name__ == "__main__":
    main()
