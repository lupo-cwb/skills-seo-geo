# seo-crawler

Rastreador de site **opcional** para usar **antes** das skills de SEO e GEO. Ele não é uma skill: é um processo de coleta. Ele gera os insumos de rastreio que as skills pedem quando você não tem um rastreador de site, ou quando a versão gratuita do seu rastreador limita o número de URLs.

Funciona só em ambientes que executam código: Claude Code, Claude com execução de código, agentes ou o seu próprio terminal. Em chats sem execução de código, use outro rastreador e siga normalmente com as skills.

## O que ele entrega

Uma pasta (por padrão `rastreio/`) com:

| Arquivo | Conteúdo |
|---|---|
| `urls.csv` | Uma linha por URL: status, indexabilidade, canonical, título, meta description, H1, headings, headings em pergunta, profundidade, como a URL foi descoberta (link ou sitemap), links internos, links no corpo do texto, contagem de palavras, headings, listas e tabelas por 1.000 palavras, dados estruturados, data visível, Open Graph, imagens sem texto alternativo e o resultado do robots.txt |
| `links.csv` | Cada link interno (origem, destino) e se ele está no corpo do texto ou no template (menu, cabeçalho, rodapé, barra lateral) |
| `sitemap_urls.csv` | URLs declaradas nos sitemaps e se foram rastreadas |
| `resumo.json` | Contagens, limite atingido, cobertura e a observação "amostra" ou "rastreio completo" |
| `relatorio.html` | Resumo visual de tudo, com a identidade visual de lucas-cassapula.com.br: cards de status, universos de URLs (rastreáveis × declaradas), achados com o denominador de cada linha e exemplos, tabela por template e a lista de URLs com busca, filtros e ordenação. Abre em qualquer navegador e acompanha o tema claro ou escuro do sistema |

### Para qual skill serve cada coisa

| Skill | O que usar |
|---|---|
| `seo-auditoria-tecnica-priorizada` | `urls.csv` (status, indexabilidade, canonical, títulos, profundidade, robots) e `sitemap_urls.csv` para cruzar os universos **rastreáveis × declaradas**. Com `--renderizar`, as colunas `render_*` comparam o HTML cru com o renderizado |
| `seo-diagnostico-conteudo-pruning` | Bloco **Rastreio** e **Inventário**: status, indexabilidade, canonical, contagem de palavras, headings, listas e tabelas por 1.000 palavras, profundidade, links internos recebidos, links no corpo do texto, data visível e páginas órfãs |
| `seo-presenca-buscas-ia` | Inventário de URLs com o tipo de página (`template`) |
| `seo-pesquisa-pauta-palavras-chave` | Inventário de URLs para o mapeamento cluster → URL e a coluna `headings_em_pergunta` |

## Instalação

```bash
pip install -r requirements.txt
# só se for renderizar JavaScript:
pip install playwright && playwright install chromium
```

## Uso

```bash
# rastreio simples, até 500 URLs, 1 segundo entre requisições
python seo_crawler.py https://www.exemplo.com.br

# amostra estratificada: até 30 URLs por template, com padrões de URL definidos por você
python seo_crawler.py https://www.exemplo.com.br --amostra-por-template 30 \
  --template produto=/p/ --template categoria=/c/ --template blog=/blog/

# com renderização de JavaScript (mais lento)
python seo_crawler.py https://www.exemplo.com.br --max-urls 200 --renderizar

# testar o robots.txt como o robô do buscador
python seo_crawler.py https://www.exemplo.com.br --robots-ua Googlebot
```

Principais opções:

| Opção | Padrão | Para que serve |
|---|---|---|
| `--max-urls` | 500 | Limite de URLs rastreadas |
| `--atraso` | 1.0 | Segundos entre requisições. Não reduza em sites de terceiros |
| `--timeout` | 20 | Segundos de espera por resposta |
| `--amostra-por-template` | desligado | Máximo de páginas HTML 200 por template (redirecionamentos e bloqueadas não consomem a cota) |
| `--template NOME=REGEX` | pasta da URL | Define como classificar as URLs em templates (pode repetir) |
| `--excluir REGEX` | nenhum | Não rastreia URLs que casem com o padrão |
| `--renderizar` | desligado | Renderiza com navegador headless e compara com o HTML cru |
| `--navegador CAMINHO` | do Playwright | Executável do Chromium, se não for o padrão |
| `--robots-ua` | o do próprio rastreador | User agent usado para testar as regras do robots.txt |
| `--ignorar-robots` | desligado | Rastreia também as URLs bloqueadas. Use só em site próprio |
| `--sem-sitemap` | desligado | Não lê os sitemaps |
| `--max-sitemap` | 50000 | Limite de URLs lidas dos sitemaps |
| `--host-extra` | nenhum | Outro host tratado como interno (pode repetir) |
| `--user-agent` | `seo-crawler/…` | User agent enviado nas requisições |
| `--saida` | `rastreio` | Pasta de saída |
| `--sem-relatorio` | desligado | Não gera o `relatorio.html` |

## Configurações: o que acontece em cada escolha

Se você não quiser mexer em nada, o crawler usa os padrões abaixo. A IA deve apresentar esta tabela antes de rodar e perguntar se você quer mudar algo.

| Configuração | Padrão | O que acontece | Quando mudar |
|---|---|---|---|
| Velocidade (`--atraso`) | 1 segundo entre requisições | Cada página espera esse tempo antes de ser pedida. 500 URLs levam cerca de 10 minutos. Se o servidor responder 429 ou 5xx, o crawler dobra a espera sozinho e para depois de 5 erros 5xx seguidos | Aumente para 2 a 5 s em sites de terceiros ou em hospedagem pequena. Diminua só em site próprio, com infraestrutura que aguente |
| Limite de URLs (`--max-urls`) | 500 | O rastreio para ao chegar no limite. Se sobrarem URLs, o resultado é **amostra**: profundidade, órfãs e links recebidos valem só para o que foi rastreado | Use um valor acima do total de URLs do sitemap para um rastreio completo. O crawler mostra esse total antes de começar |
| Amostra por template (`--amostra-por-template`) | desligada | Com um número, rastreia no máximo essa quantidade de páginas HTML 200 por template. Basta para achar problemas de template, mas não cobre todas as URLs | Em sites grandes, ou quando o limite não cobre o sitemap |
| Renderização de JavaScript (`--renderizar`) | desligada | Abre cada página também num navegador headless e compara o HTML cru com o renderizado. Cada URL vira duas cargas, com o dobro do tempo e mais peso no servidor. Exige instalar o Playwright | Em sites que montam conteúdo, links, título ou canonical por JavaScript |
| User agent (`--user-agent`) | `seo-crawler/0.2.0 (+link da biblioteca)` | É assim que o crawler se identifica para o servidor e nos logs | Raramente. Nunca se passe pelo robô de um buscador: é falsificação, e firewalls validam esses robôs pelo IP |
| Robô usado no teste do robots.txt (`--robots-ua`) | o próprio user agent do crawler | Define qual grupo de regras do robots.txt é aplicado. O crawler segue as regras desse grupo | Use `Googlebot` para ver o site como o buscador o vê no robots.txt, sem trocar o user agent enviado |
| Ignorar o robots.txt (`--ignorar-robots`) | desligado | Também baixa as URLs bloqueadas. Não funciona se o robots.txt estiver indisponível | Só em site próprio, com autorização |

Antes de começar, o crawler mostra o plano: total de URLs no sitemap, limite, velocidade, tempo estimado e se o resultado deve sair como amostra.

## Como pedir na conversa com a IA

Em um ambiente com execução de código, cole o link deste repositório e peça, por exemplo:

> Use o seo-crawler deste repositório para rastrear https://www.exemplo.com.br com amostra de 30 URLs por template. Depois use o resultado como o rastreio da skill seo-auditoria-tecnica-priorizada.

A IA deve:
1. Apresentar a tabela de configurações acima, com os padrões e o que acontece em cada escolha, e perguntar se você quer mudar algo. Se você não quiser mexer, seguir com os padrões.
2. Confirmar que você tem autorização para rastrear o site.
3. Rodar o rastreador, mostrar o `resumo.json` e entregar o `relatorio.html`.
4. Dizer se o resultado é **amostra** ou **rastreio completo** antes de passar os dados para a skill.

## Como ele decide

- **Descoberta, em duas fases:** lê o `robots.txt` e os sitemaps declarados (ou `/sitemap.xml`), de forma recursiva e só do próprio site. Na fase 1, segue os links internos a partir da URL inicial, em largura, o que dá a profundidade real. Na fase 2, rastreia as URLs que só aparecem no sitemap. A coluna `descoberta` diz em qual fase cada URL entrou.
- **robots.txt:** interpreta no padrão do Google (curingas `*` e `$`, a regra mais longa vence e, em empate, `allow` vence; grupo escolhido pelo nome do robô) e registra a regra aplicada a cada URL. URLs bloqueadas não são baixadas. Se o `robots.txt` responder 4xx, tudo é permitido. Se responder 5xx, 429 ou não responder, tudo fica bloqueado e nenhuma página é baixada.
- **Freio para o servidor:** respeita `Retry-After` em 429 e 503, dobra o atraso a cada 429 ou 5xx e interrompe o rastreio depois de 5 erros 5xx seguidos.
- **Redirecionamentos:** não são seguidos automaticamente. Cada salto vira uma linha com `redireciona_para`, para que as cadeias apareçam.
- **Links no corpo do texto:** os links dentro de `<main>` ou `<article>`, sem `nav`, `header`, `footer`, `aside` e formulários. O `header` de dentro do artigo (título e autor) também sai. Em sites sem essas tags, o resultado é aproximado. Links com `nofollow` são contados.
- **Headings, listas e tabelas por 1.000 palavras:** H2 a H6, listas e tabelas do corpo do texto divididos pelas palavras do corpo. É um sinal aproximado de quanto o texto é fácil de escanear.
- **Indexável (pelo rastreio):** status 200, sem `noindex` ou `none` nas metas `robots` e `googlebot` ou no cabeçalho `X-Robots-Tag`, e com canonical ausente ou autorreferente. Quem confirma a indexação é o painel do buscador.
- **Duplicados:** título e meta description duplicados são medidos entre as páginas indexáveis.
- **Profundidade:** a menor distância em cliques a partir da URL inicial, calculada na fase 1. URLs encontradas só pelo sitemap ficam sem profundidade.
- **Headings em pergunta:** H2 e H3 que terminam com `?` ou começam com palavras interrogativas (como, o que, qual, por que etc.). As palavras em inglês só valem em páginas com `lang` em inglês. É uma contagem aproximada.

## Limitações

- **Sites grandes:** use `--amostra-por-template`. Uma amostra boa não garante todas as URLs.
- **Limite atingido:** quando o limite acaba na fase 1, as URLs só do sitemap não são rastreadas, e profundidade, órfãs e links recebidos valem só para as URLs rastreadas. O relatório mostra essa ressalva.
- **Fontes do relatório** vêm do Google Fonts. Sem internet, o relatório usa a fonte do sistema.
- **Proteções contra robôs** (firewall, CDN) podem bloquear o rastreador e parecer erro do site. Confira pela inspeção ao vivo do painel do buscador antes de concluir.
- **Contagem de palavras** é relativa: serve para comparar páginas entre si.
- Não mede performance de campo, não lê logs e não acessa o painel do buscador. Esses dados vêm de outras fontes indicadas em cada skill.

## Rastreio responsável

Rastreie apenas sites que você tem autorização para analisar. Mantenha o atraso entre requisições e o user agent identificado. Não use `--ignorar-robots` em sites de terceiros.

## Licença e autor

Lucas Cassapula · [lucas-cassapula.com.br](https://lucas-cassapula.com.br) · Licença [MIT](LICENSE).
