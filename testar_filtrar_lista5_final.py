#!/usr/bin/env python3
import re
import sys
from urllib.parse import urljoin, urlsplit, urlunsplit
import requests

PL = '/home/runner/work/JCTVV/JCTVV/lista5.m3u'
H = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/124.0 Safari/537.36',
    'Accept': '*/*',
}
TIMEOUT = 25


def inherit(base, ref):
    if '?' in base:
        return base
    q = urlsplit(ref).query
    if not q:
        return base
    s, n, p, _, f = urlsplit(base)
    return urlunsplit((s, n, p, q, f))


def playlist_urls(text, kind):
    if kind == 'variant':
        return re.findall(r'(?m)^(?!#)(\S+\.m3u8\S*)$', text)
    return re.findall(r'(?m)^(?!#)(\S+\.(?:ts|m4s|mp4|mp4a|aac|cmfv|cmfa))\S*$', text)


def check_segment(url):
    try:
        r = requests.get(url, headers=H, timeout=TIMEOUT, stream=True)
        if r.status_code != 200:
            return False, f'seg HTTP {r.status_code}'
        b = next(r.iter_content(65536), b'')
        r.close()
        magic = (len(b) > 0 and b[0] == 0x47) or any(
            k in b[:64] for k in (b'ftyp', b'styp', b'moof', b'mdat', b'sidx'))
        if len(b) < 1024:
            return False, f'seg pequeno ({len(b)}b)'
        if not magic:
            return False, 'seg sem assinatura valida'
        return True, 'ok'
    except Exception as e:
        return False, type(e).__name__


def test_stream(url):
    try:
        r = requests.get(url, headers=H, timeout=TIMEOUT)
        if r.status_code != 200:
            return False, f'HTTP {r.status_code}'
        if '#EXTM3U' not in r.text:
            return False, 'nao e playlist m3u8'

        text = r.text
        # playlist com segmentos diretos
        segs = playlist_urls(text, 'segment')
        if segs:
            return check_segment(inherit(urljoin(url, segs[-1]), url))

        # master playlist -> variante
        vars_ = playlist_urls(text, 'variant')
        if not vars_:
            return False, 'playlist sem variantes/segmentos'
        errors = []
        for v in vars_:
            vurl = inherit(urljoin(url, v), url)
            try:
                vr = requests.get(vurl, headers=H, timeout=TIMEOUT)
            except Exception as e:
                errors.append(type(e).__name__)
                continue
            if vr.status_code != 200:
                errors.append(f'var HTTP {vr.status_code}')
                continue
            vtext = vr.text
            if '#EXTM3U' not in vtext:
                errors.append('var nao e m3u8')
                continue
            vsegs = playlist_urls(vtext, 'segment')
            if not vsegs:
                # aninhado: mais um nivel de variantes
                vvars = playlist_urls(vtext, 'variant')
                if vvars:
                    v2url = inherit(urljoin(vurl, vvars[0]), vurl)
                    try:
                        v2 = requests.get(v2url, headers=H, timeout=TIMEOUT)
                        if v2.status_code == 200 and '#EXTM3U' in v2.text:
                            vsegs = playlist_urls(v2.text, 'segment')
                            if vsegs:
                                vurl = v2url
                                vtext = v2.text
                    except Exception:
                        pass
            if not vsegs:
                errors.append('var sem segmentos')
                continue
            ok, reason = check_segment(inherit(urljoin(vurl, vsegs[-1]), vurl))
            if ok:
                return True, 'ok'
            errors.append(reason)
        return False, errors[-1] if errors else 'falhou'
    except Exception as e:
        return False, type(e).__name__


def main():
    with open(PL, encoding='utf-8') as f:
        lines = [l.rstrip('\n').rstrip('\r') for l in f]

    hdr = lines[0] if lines else '#EXTM3U'
    entries = []
    pending = None
    for l in lines[1:]:
        if l.startswith('#EXTINF'):
            pending = l
        elif l.startswith('#'):
            continue
        elif pending is not None:
            entries.append((pending, l.strip()))
            pending = None

    kept = []
    removed = []
    seen = {}

    for extinf, url in entries:
        name = extinf.rsplit(',', 1)[-1].strip()
        sys.stdout.write(f'Testando: {name[:45]:45s} ... ')
        sys.stdout.flush()

        if url in seen:
            ok, reason = seen[url]
            reason = f'cache:{reason}'
        else:
            ok, reason = test_stream(url)
            seen[url] = (ok, reason)

        if ok:
            print('OK')
            kept.append((extinf, url))
        else:
            print(f'FALHOU ({reason})')
            removed.append((name, url, reason))

    out = [hdr]
    for extinf, url in kept:
        out.append(extinf)
        out.append(url)
    with open(PL, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')

    print('\n--- Resultado ---')
    print(f'Total testado: {len(entries)}')
    print(f'Funcionando:   {len(kept)}')
    print(f'Removidos:     {len(removed)}')
    for name, url, reason in removed:
        print(f'  REMOVIDO: {name} | {reason} | {url}')
    print(f'\nArquivo {PL} atualizado.')


if __name__ == '__main__':
    main()
