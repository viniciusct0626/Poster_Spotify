#!/usr/bin/env python3
"""
Gerador de Pôster/Mosaico de Playlist do Spotify
==================================================

Recebe a URL de uma playlist pública do Spotify e gera automaticamente
uma arte em alta resolução (pronta para impressão em 62cm x 51cm a 300 DPI)
contendo as capas dos álbuns de todas as músicas da playlist, organizadas
em um mosaico com identificação de música/artista, cabeçalho informativo
e Spotify Code apontando para a playlist.

Uso:
    python main.py "https://open.spotify.com/playlist/XXXXXXXXXXXX"

Configuração:
    Veja o arquivo .env (baseado em .env.example) para as credenciais
    da API do Spotify, e as variáveis de CONFIGURAÇÃO logo abaixo dos
    imports para personalizar o resultado.
"""

import os
import re
import sys
import random
import textwrap
from urllib.parse import quote
from datetime import datetime
from io import BytesIO

import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps
from dotenv import load_dotenv
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from spotipy.cache_handler import CacheFileHandler
import qrcode
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas


# ============================================================
# CONFIGURAÇÃO (edite conforme desejar)
# ============================================================

# Ordenação das músicas no mosaico:
#   "original"  -> mantém a ordem da playlist
#   "random"    -> embaralha aleatoriamente
ORDER_MODE = "original"

# Dimensões físicas finais do pôster (em centímetros)
LARGURA_CM = 62
# 62 ÷ 50 = 1,24:1 — entre 6:5 (1,20:1) e 5:4 (1,25:1).
ALTURA_CM = 50
DPI = 300

# Estilo visual inspirado na arte de referência: mosaico sem frestas sobre
# fundo preto, informações da playlist no rodapé e Spotify Code verde.
BACKGROUND_COLOR = "black"

# Margem externa proporcional (aproximadamente 5% da menor dimensão)
MARGIN_RATIO = 0.05

# Espaçamento entre as capas: zero cria um único mosaico contínuo.
GRID_GAP_RATIO = 0

# Pastas de trabalho
CAPAS_DIR = "capas"
OUTPUT_DIR = "output"

# Nome dos arquivos finais
OUTPUT_PNG = os.path.join(OUTPUT_DIR, "mosaico_playlist.png")
OUTPUT_PDF = os.path.join(OUTPUT_DIR, "mosaico_playlist.pdf")

# Tamanho máximo de caracteres exibidos no nome da música / artista
MAX_TITLE_CHARS = 40
MAX_ARTIST_CHARS = 32


# ============================================================
# CÁLCULO DE RESOLUÇÃO FINAL
# ============================================================

def cm_to_px(cm, dpi=DPI):
    """Converte centímetros para pixels na resolução informada."""
    return int(round((cm / 2.54) * dpi))


LARGURA_PX = cm_to_px(LARGURA_CM)
ALTURA_PX = cm_to_px(ALTURA_CM)


# ============================================================
# UTILITÁRIOS DE FONTE
# ============================================================

_FONT_CANDIDATES_REGULAR = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:\\Windows\\Fonts\\arial.ttf",
    "arial.ttf",
]

_FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
    "arialbd.ttf",
]

_font_cache = {}


def load_font(size, bold=False):
    """
    Carrega uma fonte TrueType de um conjunto de caminhos comuns do sistema.
    Utiliza cache para evitar recarregar a mesma fonte várias vezes.
    Caso nenhuma fonte TrueType seja encontrada, cai para a fonte padrão
    do Pillow (bitmap, sem escala perfeita, mas evita falha total).
    """
    key = (size, bold)
    if key in _font_cache:
        return _font_cache[key]

    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR
    font = None
    for path in candidates:
        try:
            if os.path.exists(path):
                font = ImageFont.truetype(path, size)
                break
        except Exception:
            continue

    if font is None:
        # Última tentativa: pedir ao Pillow para resolver pelo nome (pode
        # funcionar em alguns sistemas mesmo sem caminho absoluto).
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)
        except Exception:
            font = ImageFont.load_default()

    _font_cache[key] = font
    return font


# ============================================================
# BARRA DE PROGRESSO SIMPLES (sem dependências externas)
# ============================================================

def print_progress(current, total, prefix="", length=36):
    """Imprime uma barra de progresso simples no terminal."""
    total = max(total, 1)
    fraction = min(current / total, 1.0)
    filled = int(length * fraction)
    # Use apenas ASCII: o console padrão do Windows nem sempre suporta █.
    bar = "#" * filled + "-" * (length - filled)
    sys.stdout.write(f"\r{prefix} |{bar}| {current}/{total} ({fraction * 100:5.1f}%)")
    sys.stdout.flush()
    if current >= total:
        sys.stdout.write("\n")


# ============================================================
# 1. COLETA DE DADOS DO SPOTIFY
# ============================================================

def extract_playlist_id(playlist_url):
    """
    Extrai o ID da playlist a partir de uma URL do Spotify.
    Aceita formatos como:
      https://open.spotify.com/playlist/ID
      https://open.spotify.com/playlist/ID?si=...
      spotify:playlist:ID
    """
    playlist_url = playlist_url.strip()

    match = re.search(r"playlist/([a-zA-Z0-9]+)", playlist_url)
    if match:
        return match.group(1)

    match = re.search(r"playlist:([a-zA-Z0-9]+)", playlist_url)
    if match:
        return match.group(1)

    # Já pode ser apenas o ID puro
    if re.fullmatch(r"[a-zA-Z0-9]+", playlist_url):
        return playlist_url

    raise ValueError(
        f"Não foi possível extrair o ID da playlist a partir de: {playlist_url}"
    )

def get_spotify_client():
    """
    Cria cliente autenticado do Spotify usando OAuth.
    """
    load_dotenv()

    client_id = os.getenv("SPOTIPY_CLIENT_ID")
    client_secret = os.getenv("SPOTIPY_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise EnvironmentError(
            "As credenciais SPOTIPY_CLIENT_ID e SPOTIPY_CLIENT_SECRET não foram encontradas."
        )

    cache_handler = CacheFileHandler(cache_path=".spotifycache")

    auth_manager = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri="http://127.0.0.1:8888/callback",
        scope="playlist-read-private playlist-read-collaborative",
        cache_handler=cache_handler
    )

    return spotipy.Spotify(auth_manager=auth_manager)


def get_cover_url(track):
    """Retorna a primeira URL de capa válida presente no álbum da faixa."""
    album = track.get("album") or {}
    for image in album.get("images") or []:
        if isinstance(image, dict) and image.get("url"):
            return image["url"]
    return None


def get_complete_track(sp, track_id):
    """
    Obtém os dados completos de uma faixa.

    A rota de itens da playlist pode devolver objetos simplificados (sem
    ``album.images``), mesmo para faixas disponíveis. Nesse caso, a rota de
    faixa devolve o álbum completo e permite recuperar a capa.
    """
    try:
        return sp.track(track_id)
    except spotipy.exceptions.SpotifyException as exc:
        print(f"Não foi possível detalhar a faixa {track_id}: {exc}")
    except Exception as exc:
        print(f"Erro ao detalhar a faixa {track_id}: {exc}")
    return None


def fetch_playlist_data(sp, playlist_id):
    """
    Busca todos os dados necessários da playlist, com paginação completa
    (mais de 100 músicas) e remoção de duplicadas.

    Retorna:
        playlist_name (str)
        tracks (list[dict]) com chaves: name, artist, album, cover_url, id
    """
    try:
        playlist_info = sp.playlist(playlist_id, fields="name,owner(display_name)")
        playlist_name = playlist_info.get("name", "Minha Playlist")
        playlist_owner = (playlist_info.get("owner") or {}).get("display_name", "Spotify")
    except spotipy.exceptions.SpotifyException as exc:
        raise RuntimeError(
            f"Não foi possível acessar a playlist (verifique se ela é pública "
            f"e se o ID está correto). Detalhe: {exc}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(f"Erro inesperado ao buscar a playlist: {exc}") from exc

    tracks = []
    seen_ids = set()
    offset = 0
    limit = 100
    total = None

    print("Buscando músicas da playlist...")
    while True:
        try:
            page = sp.playlist_items(
                playlist_id,
                offset=offset,
                limit=limit,
                additional_types=["track"],
            )
        except spotipy.exceptions.SpotifyException as exc:
            raise RuntimeError(f"Erro ao buscar músicas (offset={offset}): {exc}") from exc
        except Exception as exc:
            raise RuntimeError(f"Erro de rede ao buscar músicas: {exc}") from exc

        if total is None:
            total = page.get("total", 0)

        items = page.get("items", [])
        if not items:
            break

        for item in items:
            # A API antiga usa ``track``; a rota atual de itens de playlist
            # usa ``item``. Aceitamos ambos para manter compatibilidade.
            track = item.get("track") or item.get("item")
            if not track:
                continue  # música removida/indisponível

            track_id = track.get("id")
            if not track_id or track_id in seen_ids:
                continue  # ignora duplicadas e faixas sem id (ex: locais)
            seen_ids.add(track_id)

            # Algumas respostas de playlist trazem uma faixa simplificada e
            # omitem as imagens do álbum. Complete-a antes de descartá-la.
            if not get_cover_url(track):
                complete_track = get_complete_track(sp, track_id)
                if complete_track:
                    track = complete_track

            artists = track.get("artists") or []
            artist_name = artists[0]["name"] if artists else "Artista Desconhecido"

            album = track.get("album") or {}
            cover_url = get_cover_url(track)

            if not cover_url:
                print(f"Sem capa: {track.get('name')} - {artist_name}")
                continue

            tracks.append(
                {
                    "id": track_id,
                    "name": track.get("name", "Faixa desconhecida"),
                    "artist": artist_name,
                    "album": album.get("name", ""),
                    "cover_url": cover_url,
                }
            )

        offset += limit
        print_progress(min(offset, total), total, prefix="  Catalogando")

        if page.get("next") is None:
            break

    if not tracks:
        raise RuntimeError(
            "Nenhuma música com capa disponível foi encontrada nessa playlist."
        )

    return playlist_name, playlist_owner, tracks


# ============================================================
# 2. DOWNLOAD DAS CAPAS
# ============================================================

def sanitize_filename(name):
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:80]


def download_covers(tracks, capas_dir=CAPAS_DIR):
    """
    Baixa todas as capas de álbum para a pasta local, com tratamento
    de erros (pulando faixas que falharem) e barra de progresso.
    Retorna a lista de tracks atualizada apenas com download bem-sucedido,
    incluindo o caminho local do arquivo em 'local_path'.
    """
    os.makedirs(capas_dir, exist_ok=True)
    valid_tracks = []
    total = len(tracks)

    print("Baixando capas dos álbuns...")
    for idx, track in enumerate(tracks, start=1):
        filename = f"{idx:04d}_{sanitize_filename(track['id'])}.jpg"
        filepath = os.path.join(capas_dir, filename)

        try:
            response = requests.get(track["cover_url"], timeout=15)
            response.raise_for_status()
            image = Image.open(BytesIO(response.content))
            image = image.convert("RGB")
            image.save(filepath, quality=95)
            track["local_path"] = filepath
            valid_tracks.append(track)
        except Exception as exc:
            print(
                f"\n  Aviso: falha ao baixar capa de '{track['name']}' "
                f"({track['artist']}): {exc}. Faixa ignorada."
            )

        print_progress(idx, total, prefix="  Download")

    if not valid_tracks:
        raise RuntimeError("Nenhuma capa pôde ser baixada com sucesso.")

    return valid_tracks


# ============================================================
# 3. PERSONALIZAÇÃO DE CADA CAPA
# ============================================================

def truncate_text(text, max_chars):
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def draw_text_with_shadow(draw, xy, text, font, fill="white", shadow_color=(0, 0, 0, 160), offset=2):
    x, y = xy
    draw.text((x + offset, y + offset), text, font=font, fill=shadow_color, anchor="mm")
    draw.text((x, y), text, font=font, fill=fill, anchor="mm")


def personalize_cover(track, cell_size):
    """
    Abre a capa original, redimensiona mantendo proporção quadrada
    com alta qualidade, e adiciona uma faixa semitransparente na parte
    inferior com o nome da música e do artista (texto centralizado,
    branco, com sombra suave, quebra automática de linha e truncamento).
    """
    try:
        img = Image.open(track["local_path"]).convert("RGB")
    except Exception:
        # Cria uma capa de fallback (cinza) caso o arquivo esteja corrompido
        img = Image.new("RGB", (600, 600), (60, 60, 60))

    # Corta para quadrado perfeito (centralizado) antes de redimensionar
    img = ImageOps.fit(img, (cell_size, cell_size), method=Image.LANCZOS, centering=(0.5, 0.5))

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    band_height = int(cell_size * 0.30)
    band_top = cell_size - band_height

    # Faixa semitransparente com gradiente suave (mais escura embaixo)
    for y in range(band_top, cell_size):
        progress = (y - band_top) / max(band_height, 1)
        alpha = int(150 * progress + 60)
        draw.line([(0, y), (cell_size, y)], fill=(0, 0, 0, alpha))

    title = truncate_text(track["name"], MAX_TITLE_CHARS)
    artist = truncate_text(track["artist"], MAX_ARTIST_CHARS)

    title_font_size = max(int(cell_size * 0.052), 10)
    artist_font_size = max(int(cell_size * 0.042), 9)
    title_font = load_font(title_font_size, bold=True)
    artist_font = load_font(artist_font_size, bold=False)

    # Quebra automática de linha do título (até 2 linhas)
    max_line_chars = max(int(cell_size / (title_font_size * 0.62)), 8)
    wrapped_title = textwrap.wrap(title, width=max_line_chars, max_lines=2, placeholder="…")
    if not wrapped_title:
        wrapped_title = [title]

    center_x = cell_size / 2
    line_spacing = title_font_size * 1.15
    text_block_height = len(wrapped_title) * line_spacing + artist_font_size * 1.4
    start_y = band_top + (band_height - text_block_height) / 2 + line_spacing / 2
    start_y = max(start_y, band_top + line_spacing / 2)

    y_cursor = start_y
    for line in wrapped_title:
        draw_text_with_shadow(draw, (center_x, y_cursor), line, title_font)
        y_cursor += line_spacing

    y_cursor += artist_font_size * 0.3
    draw_text_with_shadow(draw, (center_x, y_cursor), artist, artist_font, fill=(230, 230, 230))

    result = Image.alpha_composite(img.convert("RGBA"), overlay)
    return result.convert("RGB")


# ============================================================
# 4. LAYOUT AUTOMÁTICO DO MOSAICO
# ============================================================

def compute_grid(n_items, usable_w, usable_h, gap):
    """
    Calcula o número de linhas e colunas que melhor distribui n_items
    células quadradas dentro da área útil (usable_w x usable_h),
    minimizando espaços vazios e mantendo a proporção da área.

    Retorna (rows, cols, cell_size).
    """
    aspect = usable_w / usable_h

    best = None  # (waste, aspect_diff, cols, rows)
    approx_cols = max(1, round((n_items * aspect) ** 0.5))

    search_range = range(max(1, approx_cols - 8), approx_cols + 9)
    for cols in search_range:
        if cols <= 0:
            continue
        rows = -(-n_items // cols)  # ceil division
        waste = rows * cols - n_items
        grid_aspect = cols / rows
        aspect_diff = abs(grid_aspect - aspect)
        candidate = (waste, aspect_diff, cols, rows)
        if best is None or candidate[:2] < best[:2]:
            best = candidate

    _, _, cols, rows = best
    cell_size = int(min(
        (usable_w - (cols - 1) * gap) / cols,
        (usable_h - (rows - 1) * gap) / rows,
    ))
    return rows, cols, cell_size


# ============================================================
# 5-6. MONTAGEM FINAL DO PÔSTER (DESIGN PREMIUM)
# ============================================================

def generate_qr_code(playlist_url, size_px):
    """Gera um QR Code convencional como fallback de compatibilidade."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(playlist_url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    qr_img = qr_img.resize((size_px, size_px), Image.LANCZOS)
    return qr_img


def generate_spotify_code(playlist_id, width_px, background="1DB954", bars="white"):
    """Baixa o Spotify Code oficial, lido pela câmera do aplicativo Spotify."""
    spotify_uri = f"spotify:playlist:{playlist_id}"
    source_width = max(640, min(width_px, 2000))
    endpoint = (
        "https://scannables.scdn.co/uri/plain/png/"
        f"{background}/{bars}/{source_width}/{quote(spotify_uri, safe='')}"
    )
    try:
        response = requests.get(endpoint, timeout=20)
        response.raise_for_status()
        code = Image.open(BytesIO(response.content)).convert("RGB")
        height = max(1, round(width_px * code.height / code.width))
        return code.resize((width_px, height), Image.LANCZOS)
    except Exception as exc:
        print(f"Aviso: não foi possível baixar o Spotify Code: {exc}")
        return None


def build_poster(tracks, playlist_name, playlist_owner, playlist_url, playlist_id):
    """Monta um mosaico horizontal com cápsula de título e Spotify Code."""
    white = (245, 245, 245)
    canvas = Image.new("RGB", (LARGURA_PX, ALTURA_PX), (45, 45, 45))
    draw = ImageDraw.Draw(canvas)
    margin = int(LARGURA_PX * 0.05)

    # O mosaico ocupa o topo inteiro. Para não haver áreas vazias, a última
    # linha é completada repetindo capas da própria playlist quando necessário.
    mosaic_h = ALTURA_PX
    cols = max(1, round((len(tracks) * LARGURA_PX / mosaic_h) ** 0.5))
    rows = -(-len(tracks) // cols)
    cell_size = max(-(-LARGURA_PX // cols), -(-mosaic_h // rows))
    grid_w, grid_h = cols * cell_size, rows * cell_size
    grid_left = (LARGURA_PX - grid_w) // 2
    grid_top = (mosaic_h - grid_h) // 2

    print("Montando mosaico sem espaços...")
    capacity = rows * cols
    for idx in range(capacity):
        track = tracks[idx % len(tracks)]
        x = grid_left + (idx % cols) * cell_size
        y = grid_top + (idx // cols) * cell_size
        # Cada capa recebe uma faixa translúcida discreta com título e artista,
        # mantendo as células encostadas, sem bordas ou espaços entre elas.
        cover = personalize_cover(track, cell_size)
        canvas.paste(cover, (x, y))
        print_progress(idx + 1, capacity, prefix="  Renderizando")

    draw = ImageDraw.Draw(canvas)

    # Escurecimento sutil do mosaico para a cápsula central permanecer legível.
    darken = Image.new("RGBA", canvas.size, (0, 0, 0, 92))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), darken).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    # Cápsula central, inspirada na primeira referência.
    title_font = load_font(int(LARGURA_PX * 0.024), bold=True)
    card_w, card_h = int(LARGURA_PX * 0.20), int(ALTURA_PX * 0.13)
    spotify_code = generate_spotify_code(playlist_id, int(card_w * 0.68), background="000000", bars="white")
    if spotify_code is None:
        spotify_code = generate_qr_code(playlist_url, int(card_h * 0.72))
    display_title = truncate_text(playlist_name.upper(), 22)
    card_x = int((LARGURA_PX - card_w) / 2)
    card_y = ALTURA_PX - margin - card_h
    draw.rounded_rectangle((card_x, card_y, card_x + card_w, card_y + card_h), radius=card_h // 2, fill=(0, 0, 0))
    draw.text((LARGURA_PX / 2, card_y + int(card_h * 0.31)), display_title, font=title_font, fill=white, anchor="mm")
    code_x = int(card_x + (card_w - spotify_code.width) / 2)
    code_y = int(card_y + card_h * 0.45)
    canvas.paste(spotify_code, (code_x, code_y))
    return canvas


# ============================================================
# EXPORTAÇÃO
# ============================================================

def save_outputs(canvas):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print("Salvando PNG em alta resolução...")
    canvas.save(OUTPUT_PNG, dpi=(DPI, DPI), quality=95, optimize=True)

    print("Gerando PDF para impressão...")
    width_pt = LARGURA_CM / 2.54 * 72
    height_pt = ALTURA_CM / 2.54 * 72

    c = pdf_canvas.Canvas(OUTPUT_PDF, pagesize=(width_pt, height_pt))
    c.drawImage(
        ImageReader(canvas),
        0,
        0,
        width=width_pt,
        height=height_pt,
        preserveAspectRatio=False,
    )
    c.showPage()
    c.save()

    print(f"\nArquivos gerados com sucesso:\n  - {OUTPUT_PNG}\n  - {OUTPUT_PDF}")


# ============================================================
# FUNÇÃO PRINCIPAL
# ============================================================

def main():
    if len(sys.argv) < 2:
        print('Uso: python main.py "https://open.spotify.com/playlist/XXXXXXXXXXXX"')
        sys.exit(1)

    playlist_url = sys.argv[1]

    try:
        playlist_id = extract_playlist_id(playlist_url)
        sp = get_spotify_client()
        playlist_name, playlist_owner, tracks = fetch_playlist_data(sp, playlist_id)

        if ORDER_MODE == "random":
            random.shuffle(tracks)
        elif ORDER_MODE != "original":
            print(f"Aviso: ORDER_MODE '{ORDER_MODE}' inválido, usando 'original'.")

        tracks = download_covers(tracks)
        poster = build_poster(tracks, playlist_name, playlist_owner, playlist_url, playlist_id)
        save_outputs(poster)

    except (ValueError, EnvironmentError, RuntimeError) as exc:
        print(f"\nErro: {exc}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nOperação cancelada pelo usuário.")
        sys.exit(1)
    except Exception as exc:
        print(f"\nErro inesperado: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
