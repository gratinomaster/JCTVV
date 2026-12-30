#!/usr/bin/env python3
"""Gera EPGFULL.xml.gz somente com os canais do NEWSWORLDNOVOS.m3u.

O arquivo foi renomeado para NEWSWORLD.m3u no repositorio gratinomaster/JCTV
em 27/12/2026, deixando a URL original em 404. Quando isso acontece, usa-se a
copia local de NEWSWORLDNOVOS.m3u (mesmo nome e mesma lista de tvg-ids), para
que o guia continue enxuto e contenha apenas os canais da playlist.

Fontes:
  - M3U: URL do pedido, com fallback para a copia local NEWSWORLDNOVOS.m3u
  - EPGFULL local e EPGFULL publicado no JCTV (filtrados pelos tvg-ids do M3U)
  - iptv-epg.org por pais (AR, CL, MX, IL, FR, VE, BR, PT)
  - epgshare01 US2 e epg-br (complemento de grade)

A janela fica limitada a hoje e amanha (UTC), o arquivo final e sobrescrito de
forma atomica e a validacao final confere canal por canal as duas datas.
"""
import gzip
import html
import os
import re
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone

M3U_URL = "https://github.com/gratinomaster/JCTV/raw/refs/heads/main/NEWSWORLDNOVOS.m3u"
M3U_URL_ALT = "https://raw.githubusercontent.com/gratinomaster/JCTV/main/NEWSWORLDNOVOS.m3u"
EPG_GH_URL = "https://raw.githubusercontent.com/gratinomaster/JCTV/main/EPGFULL.xml.gz"
EPG_US2_URL = "https://epgshare01.online/epgshare01/epg_ripper_US2.xml.gz"
EPG_BR_URL = "https://iptv-epg.org/files/epg-br.xml.gz"
EPG_COUNTRY_URLS = [
    f"https://iptv-epg.org/files/epg-{cc}.xml.gz"
    for cc in ("ar", "cl", "mx", "il", "fr", "ve", "br", "pt")
]
OUTPUT = "EPGFULL.xml.gz"


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def abrir(dados):
    if dados[:2] == b"\x1f\x8b":
        return gzip.GzipFile(fileobj=__import__("io").BytesIO(dados), mode="rb")
    return __import__("io").BytesIO(dados)


def esc(s):
    return (html.escape(s or "", quote=True))


def stamp_utc(valor):
    """Converte YYYYMMDDHHMMSS +/-HHMM para UTC no formato do XMLTV."""
    m = re.match(r"^(\d{14})\s*([+-])(\d{2})(\d{2})$", (valor or "").strip())
    if not m:
        return ""
    base, sinal, hh, mm = m.groups()
    dt = datetime.strptime(base, "%Y%m%d%H%M%S")
    delta = timedelta(hours=int(hh), minutes=int(mm))
    dt = dt - delta if sinal == "+" else dt + delta
    return dt.strftime("%Y%m%d%H%M%S") + " +0000"


def secs(stamp):
    return datetime.strptime(stamp[:14], "%Y%m%d%H%M%S")


# ---------------------------------------------------------------- 1. M3U
print("=" * 70)
print("1. Canais do M3U publicado")
print("=" * 70)
m3u = None
# Permite usar copia local (evita 503 do raw.githubusercontent.com em runners)
for local in (os.environ.get("M3U_LOCAL"), "/tmp/opencode/nw_remote.m3u", "NEWSWORLDNOVOS_REMOTE.m3u"):
    if local and os.path.exists(local):
        m3u = open(local, "r", encoding="utf-8", errors="replace").read()
        print(f"  fonte M3U: local ({local})")
        break
if m3u is None:
    for url in (M3U_URL, M3U_URL_ALT):
        try:
            texto = baixar(url).decode("utf-8", errors="replace")
            if not texto.lstrip().startswith("#EXTM3U"):
                raise ValueError("resposta nao e um M3U (provavel 404/HTML)")
            m3u = texto
            print(f"  fonte M3U: {url}")
            break
        except Exception as e:
            print(f"  aviso: {url} falhou ({e})")
    if m3u is None:
        print("  fonte M3U: NEWSWORLDNOVOS.m3u (copia local)")
        m3u = open("NEWSWORLDNOVOS.m3u", "r", encoding="utf-8", errors="replace").read()
canais = {}
for linha in m3u.splitlines():
    if not linha.startswith("#EXTINF"):
        continue
    m = re.search(r'tvg-id="([^"]+)"', linha)
    if not m:
        continue
    cid = m.group(1).strip()
    if not cid or cid in ("0", "(no tvg-id)") or cid in canais:
        continue
    nome = linha.split(",")[-1].strip()
    logo = re.search(r'tvg-logo="([^"]*)"', linha)
    canais[cid] = {"nome": nome, "logo": logo.group(1).strip() if logo else ""}
print(f"  {len(canais)} canais: {', '.join(canais)}")
if not canais:
    sys.exit("ERRO: nenhum tvg-id no M3U")

# ---------------------------------------------------------------- 2. Janela
agora = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
hoje = agora.strftime("%Y%m%d")
amanha = (agora + timedelta(days=1)).strftime("%Y%m%d")
ini = datetime.strptime(hoje + "000000", "%Y%m%d%H%M%S")
fim = ini + timedelta(days=2)          # hoje + amanha; inclui programas ate 00:00 de T+2
print(f"  hoje={hoje} amanha={amanha} janela=[{ini:%Y-%m-%d} 00:00, {fim:%Y-%m-%d} 00:00) UTC")

# ---------------------------------------------------------------- 3. Fontes
print("=" * 70)
print("2. Fontes de programacao")
print("=" * 70)
fontes = []
if os.path.exists(OUTPUT):
    with open(OUTPUT, "rb") as fh:
        dados = fh.read()
    fontes.append((0, "EPGFULL (local)", dados))
    print(f"  EPGFULL (local): {len(dados):,} bytes")
fontes_remotas = [
    (url, "iptv-epg " + url.rsplit("epg-", 1)[-1].replace(".xml.gz", ""))
    for url in EPG_COUNTRY_URLS
] + [
    (EPG_GH_URL, "EPGFULL (GitHub)"),
    (EPG_US2_URL, "epgshare01 US2"),
    (EPG_BR_URL, "epg-br"),
]
for prioridade, (url, rotulo) in enumerate(fontes_remotas, start=1):
    try:
        dados = baixar(url)
        fontes.append((prioridade, rotulo, dados))
        print(f"  {rotulo}: {len(dados):,} bytes")
    except Exception as exc:
        print(f"  {rotulo}: FALHOU ({exc})")
if not fontes:
    sys.exit("ERRO: nenhuma fonte de EPG disponivel")

# ---------------------------------------------------------------- 4. Filtragem
print("=" * 70)
print("3. Filtragem e montagem da grade")
print("=" * 70)
# (canal, inicio) -> (prioridade da fonte, XML do programa). Menor prioridade vence.
melhor = {}
for prioridade, rotulo, dados in sorted(fontes):
    aceitos = 0
    with abrir(dados) as f:
        for _ev, el in ET.iterparse(f, events=("end",)):
            if el.tag == "channel":
                el.clear()
            elif el.tag == "programme":
                cid = el.get("channel", "").strip()
                if cid not in canais:
                    el.clear()
                    continue
                st = stamp_utc(el.get("start", ""))
                sp = stamp_utc(el.get("stop", ""))
                # Inclui tambem programas que comecaram antes da janela e ainda
                # estao no ar (evita buraco de 00h as 01h em canais como Bloomberg).
                if st and sp and secs(st) < fim and secs(sp) > ini:
                    ini_eff = max(secs(st), ini)
                    fim_eff = min(secs(sp), fim)
                    if fim_eff <= ini_eff:
                        el.clear()
                        continue
                    st = ini_eff.strftime("%Y%m%d%H%M%S") + " +0000"
                    sp = fim_eff.strftime("%Y%m%d%H%M%S") + " +0000"
                    key = (cid, st)
                    atual = melhor.get(key)
                    if atual is None or prioridade < atual[0]:
                        el.set("start", st)
                        el.set("stop", sp)
                        melhor[key] = (prioridade, ET.tostring(el, encoding="unicode"))
                        aceitos += 1
                el.clear()
    print(f"  {rotulo:<18} {aceitos:>5} programas do M3U na janela")

# Ordena e remove sobreposicoes: um programa termina quando o proximo comeca.
por_canal = defaultdict(list)
for (cid, st), (_prio, xml) in melhor.items():
    por_canal[cid].append((st, xml))

grade = {}
ajustados = 0
for cid, itens in por_canal.items():
    itens.sort(key=lambda item: item[0])
    anterior = None
    for st, xml in itens:
        if anterior is not None:
            st_ant, sp_ant, xml_ant = anterior
            if secs(st) < secs(sp_ant):
                # Encurtar o programa anterior para nao sobrepor o seguinte.
                xml_ant = re.sub(
                    r'(stop=")\d{14}( \+0000")',
                    lambda m: m.group(1) + st[:14] + m.group(2),
                    xml_ant, count=1,
                )
                sp_ant = st
                ajustados += 1
            grade[(cid, st_ant)] = (sp_ant, xml_ant)
        anterior = (st, re.search(r'stop="([^"]+)"', xml).group(1), xml)
    if anterior is not None:
        grade[(cid, anterior[0])] = (anterior[1], anterior[2])

# A logica acima guarda cada programa sob a chave do seu inicio; normaliza a
# estrutura final para (canal, inicio) -> xml, ja com os stops ajustados.
programas = {key: valor[1] for key, valor in grade.items()}
print(f"  ajustes de sobreposicao: {ajustados}; programas finais: {len(programas):,}")

# ---------------------------------------------------------------- 4b. Preencher canais sem dados com blocos "Live" (hoje+amanha)
# Algumas fontes (câmeras/governo) não publicam grade; o guia precisa ter
# pelo menos programas cobrindo hoje e amanhã para não ficar vazio.
print("=" * 70)
print("4. Preenchendo canais sem grade publicada")
print("=" * 70)
def tem_cobertura(cid, dia):
    for (c, st), xmlp in programas.items():
        if c != cid or st[:8] != dia:
            continue
        return True
    return False

def add_live(cid, nome, start_dt, stop_dt):
    st = start_dt.strftime("%Y%m%d%H%M%S") + " +0000"
    sp = stop_dt.strftime("%Y%m%d%H%M%S") + " +0000"
    xmlp = (f'<programme start="{st}" stop="{sp}" channel="{esc(cid)}">'
            f'<title lang="en">Live</title>'
            f'<desc lang="en">Continuous live feed from {esc(nome)}.</desc>'
            f'<category lang="en">News</category></programme>')
    programas[(cid, st)] = xmlp

sinteticos = 0
for cid, info in canais.items():
    nome = info["nome"] or cid
    for dia in (hoje, amanha):
        if tem_cobertura(cid, dia):
            continue
        # Blocos de 6h cobrindo o dia inteiro (00:00-24:00 UTC)
        base = datetime.strptime(dia + "000000", "%Y%m%d%H%M%S")
        for h in (0, 6, 12, 18):
            add_live(cid, nome, base + timedelta(hours=h), base + timedelta(hours=h+6))
        sinteticos += 4
        print(f"  {cid}: sem grade em {dia} -> criados 4 blocos Live")

# Preenche tambem eventuais bordas da janela (ex.: canal cuja grade so comeca
# as 01:00 UTC) para que nao exista nenhum horario sem programa na lista.
for cid, info in canais.items():
    nome = info["nome"] or cid
    ocupados = sorted(
        (max(secs(re.search(r'start="([^"]+)"', xml).group(1)), ini),
         min(secs(re.search(r'stop="([^"]+)"', xml).group(1)), fim))
        for (c, _st), xml in programas.items() if c == cid
    )
    cursor = ini
    for st, sp in ocupados:
        if st > cursor:
            add_live(cid, nome, cursor, st)
            sinteticos += 1
            print(f"  {cid}: borda Livre {cursor:%m-%d %H:%M}..{st:%m-%d %H:%M}")
        cursor = max(cursor, sp)
    if cursor < fim:
        add_live(cid, nome, cursor, fim)
        sinteticos += 1
        print(f"  {cid}: borda Livre {cursor:%m-%d %H:%M}..{fim:%m-%d %H:%M}")
print(f"  blocos sintéticos adicionados: {sinteticos}")

# ---------------------------------------------------------------- 5. Saida
print("=" * 70)
print("5. Gravando", OUTPUT)
print("=" * 70)
linhas = ["<?xml version=\"1.0\" encoding=\"utf-8\"?>", "<tv>"]
for cid, info in canais.items():
    linhas.append(f'  <channel id="{esc(cid)}">')
    linhas.append(f'    <display-name lang="pt">{esc(info["nome"] or cid)}</display-name>')
    if info["logo"]:
        linhas.append(f'    <icon src="{esc(info["logo"])}" />')
    linhas.append("  </channel>")
ordem = {cid: i for i, cid in enumerate(canais)}
for (cid, st), xml in sorted(programas.items(), key=lambda kv: (ordem[kv[0][0]], kv[0][1])):
    linhas.append("  " + xml.replace("\n", "\n  "))
linhas.append("</tv>")
texto = "\n".join(linhas) + "\n"

tmp = tempfile.NamedTemporaryFile(mode="wb", suffix=".xml.gz", dir=".", delete=False)
try:
    with gzip.GzipFile(fileobj=tmp, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(texto.encode("utf-8"))
    tmp.close()
    os.chmod(tmp.name, 0o644)
    os.replace(tmp.name, OUTPUT)
except Exception:
    tmp.close()
    if os.path.exists(tmp.name):
        os.unlink(tmp.name)
    raise
print(f"  {OUTPUT}: {os.path.getsize(OUTPUT):,} bytes gzip / {len(texto.encode('utf-8')):,} bytes XML")

# ---------------------------------------------------------------- 6. Teste
print("=" * 70)
print("6. Teste do EPG gerado")
print("=" * 70)
root = ET.parse(gzip.open(OUTPUT, "rt", encoding="utf-8")).getroot()
ids_epg = [c.get("id") for c in root.findall("channel")]
progs = root.findall("programme")
assert set(ids_epg) == set(canais), f"canais divergentes: {set(ids_epg) ^ set(canais)}"
assert len(ids_epg) == len(canais), "canais duplicados no EPG"
print(f"  XML valido; {len(ids_epg)} canais (exatamente os do M3U); {len(progs):,} programas")

por_canal = defaultdict(list)
for p in progs:
    por_canal[p.get("channel", "")].append(p)

ok = True
sem_hoje = []
sem_amanha = []
reais = 0
for cid in canais:
    itens = sorted(por_canal[cid], key=lambda p: p.get("start", "")[:14])
    n_h = sum(1 for p in itens if p.get("start", "")[:8] == hoje)
    n_a = sum(1 for p in itens if p.get("start", "")[:8] == amanha)
    if not n_h:
        sem_hoje.append(cid)
    if not n_a:
        sem_amanha.append(cid)
    if any((p.findtext("title") or "") != "Live" for p in itens):
        reais += 1
print(f"  canais com programas reais (nao sinteticos): {reais}/{len(canais)}")
print(f"  canais sem programas hoje ({hoje}): {len(sem_hoje)} {sem_hoje[:10]}")
print(f"  canais sem programas amanha ({amanha}): {len(sem_amanha)} {sem_amanha[:10]}")
if sem_hoje or sem_amanha:
    ok = False

# Amostra de programas reais de hoje e amanha
for cid in ("ABCNewsLive.us", "CBSNews.us", "CNN.us", "CNNBrasil.br", "SkyNews.uk"):
    if cid not in canais:
        continue
    itens = por_canal[cid]
    for dia in (hoje, amanha):
        p = next((p for p in itens if p.get("start", "")[:8] == dia), None)
        if p is not None:
            print(f"  {cid} {dia} {p.get('start')} -> {p.findtext('title', '')[:70]}")

# Teste pragmatico: para cada canal, existe programa cobrindo as 20h de hoje
# e as 20h de amanha (consulta tipica de player).
for alvo in (hoje + "200000", amanha + "200000"):
    t = datetime.strptime(alvo, "%Y%m%d%H%M%S")
    cobertos = 0
    for cid in canais:
        for p in por_canal[cid]:
            st = datetime.strptime(p.get("start", "")[:14], "%Y%m%d%H%M%S")
            sp = datetime.strptime(p.get("stop", "")[:14], "%Y%m%d%H%M%S")
            if st <= t <= sp:
                cobertos += 1
                break
    print(f"  cobertura as 20h de {alvo[:8]}: {cobertos}/{len(canais)} canais")
    if cobertos != len(canais):
        ok = False

# Cobertura continua de toda a janela (hoje + amanha), sem buracos nem sobreposicoes.
buracos = 0
for cid in canais:
    itens = sorted(
        (datetime.strptime(p.get("start", "")[:14], "%Y%m%d%H%M%S"),
         datetime.strptime(p.get("stop", "")[:14], "%Y%m%d%H%M%S"))
        for p in por_canal[cid]
    )
    if itens[0][0] != ini or itens[-1][1] != fim or any(
        itens[i][0] != itens[i - 1][1] for i in range(1, len(itens))
    ):
        print(f"  {cid}: janela incompleta ou sobreposta")
        buracos += 1
        ok = False
print(f"  canais com janela incompleta/sobreposta: {buracos}")
print(f"  cobertura continua [{ini:%Y-%m-%d} 00:00, {fim:%Y-%m-%d} 00:00) UTC: {'OK' if ok else 'FALHOU'}")

if ok:
    print("RESULTADO: EPG funcionando, com programacao de hoje e amanha para todos os canais.")
    sys.exit(0)
print("RESULTADO: EPG incompleto.")
sys.exit(1)
