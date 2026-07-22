# Gerador de Pôster/Mosaico de Playlist do Spotify

Gera automaticamente uma arte em altíssima resolução, pronta para impressão,
com as capas de todos os álbuns de uma playlist pública do Spotify em um
mosaico contínuo, sem espaços entre as capas. A arte usa fundo preto,
informações da playlist no rodapé e um Spotify Code que pode ser escaneado
dentro do aplicativo para abrir a playlist.

## Visão geral

Basta fornecer a URL de uma playlist pública do Spotify. O script:

1. Lê todas as músicas da playlist (com paginação e remoção de duplicadas).
2. Baixa as capas de álbum em maior resolução disponível.
3. Organiza as capas em uma grade contínua, sem bordas, textos ou espaços
   entre elas; quando necessário, repete capas da própria playlist para
   completar a última linha.
4. Aplica um degradê escuro ao fim do mosaico e inclui título, autor e total
   de músicas no rodapé.
5. Monta um pôster de **62 cm x 51 cm a 300 DPI**, com cabeçalho (nome da
   playlist, quantidade de músicas e data de geração), o mosaico de capas e
   um Spotify Code no rodapé, que abre a playlist ao ser lido pela câmera do
   Spotify.
6. Exporta o resultado em `output/mosaico_playlist.png` e
   `output/mosaico_playlist.pdf`.

## Instalação

Requer Python 3.9 ou superior.

```bash
# 1. Clone ou copie os arquivos do projeto para uma pasta local
cd project

# 2. (Recomendado) Crie um ambiente virtual
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# 3. Instale as dependências
pip install -r requirements.txt
```

## Obtenção das credenciais do Spotify

O script usa a API oficial do Spotify (via `spotipy`) apenas para leitura de
dados públicos — não é necessário login de usuário.

1. Acesse https://developer.spotify.com/dashboard e faça login com sua conta
   Spotify (uma conta gratuita é suficiente).
2. Clique em **Create app**.
3. Preencha o nome e a descrição do app livremente.
4. Em **Redirect URI**, informe: `http://localhost:8888/callback` (não é
   usado neste fluxo, mas o campo é obrigatório).
5. Aceite os termos e salve.
6. Na página do app criado, clique em **Settings** para visualizar o
   **Client ID** e o **Client Secret**.

## Configuração do .env

Copie o arquivo de exemplo:

```bash
cp .env.example .env
```

Edite o `.env` e preencha com suas credenciais:

```
SPOTIPY_CLIENT_ID=seu_client_id_aqui
SPOTIPY_CLIENT_SECRET=seu_client_secret_aqui
```

## Execução

```bash
python main.py "https://open.spotify.com/playlist/XXXXXXXXXXXX"
```

Nenhum outro parâmetro é necessário. O progresso da coleta, download e
renderização é exibido no terminal.

### Exemplo

```bash
python main.py "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
```

Ao final, os arquivos são gerados em:

```
output/mosaico_playlist.png
output/mosaico_playlist.pdf
```

## Personalização

Todas as opções ficam no bloco `CONFIGURAÇÃO` no topo de `main.py`:

| Variável           | Descrição                                              | Padrão      |
|--------------------|----------------------------------------------------------|-------------|
| `ORDER_MODE`       | `"original"` ou `"random"` — ordem das capas no mosaico | `"original"`|
| `LARGURA_CM`        | Largura física final do pôster                          | `62`        |
| `ALTURA_CM`         | Altura física final do pôster                           | `51`        |
| `DPI`               | Resolução de impressão                                   | `300`       |
| `BACKGROUND_COLOR`  | `"white"` ou `"black"`                                   | `"white"`   |
| `MARGIN_RATIO`      | Margem externa proporcional                              | `0.05`      |
| `MAX_TITLE_CHARS`   | Limite de caracteres do nome da música                   | `40`        |
| `MAX_ARTIST_CHARS`  | Limite de caracteres do nome do artista                  | `32`        |

Basta editar os valores e executar novamente.

### Fontes

O script procura automaticamente por fontes TrueType comuns instaladas no
sistema (DejaVu Sans no Linux, Arial no Windows/macOS). Se nenhuma for
encontrada, ele usa a fonte padrão do Pillow como último recurso — para
melhor qualidade tipográfica, recomenda-se ter uma fonte TrueType instalada
no sistema (por exemplo, `fonts-dejavu` no Linux: `apt install fonts-dejavu`).

## Estrutura do projeto

```
project/
├── main.py
├── requirements.txt
├── .env.example
├── README.md
│
├── capas/              # capas baixadas temporariamente (criado automaticamente)
│
└── output/
    ├── mosaico_playlist.png
    └── mosaico_playlist.pdf
```

## Solução de problemas

**"As credenciais SPOTIPY_CLIENT_ID e SPOTIPY_CLIENT_SECRET não foram encontradas"**
Verifique se o arquivo `.env` existe (não apenas `.env.example`) e está na
mesma pasta de `main.py`, com as credenciais preenchidas corretamente.

**"Não foi possível acessar a playlist"**
Confirme que a playlist é **pública**. Playlists privadas ou colaborativas
não são acessíveis via Client Credentials Flow (que não envolve login de
usuário).

**Erros de download de capas**
O script ignora automaticamente faixas cuja capa não pôde ser baixada
(exibindo um aviso no terminal) e continua o processamento normalmente.

**Texto cortado ou ilegível nas capas pequenas**
Playlists muito grandes geram células menores no mosaico. O script ajusta
o tamanho da fonte proporcionalmente, mas para playlists com centenas de
músicas, considere aumentar `LARGURA_CM`/`ALTURA_CM` ou reduzir `MAX_TITLE_CHARS`.

**Erro de autenticação (401/403) na API do Spotify**
Verifique se o Client ID/Secret estão corretos e se o app no Dashboard do
Spotify não foi removido ou está com restrições ativas.

**Fontes ficam com aparência genérica**
Instale uma fonte TrueType no sistema (ex: `fonts-dejavu` no Linux) para
melhor qualidade tipográfica; caso contrário, o Pillow usa uma fonte de
fallback mais simples.
