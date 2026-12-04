#!/usr/bin/env bash
# Instala (ou atualiza) o cliente da SEMA na Raspberry Pi.
#
# Na Raspberry, logado com o seu usuário:
#   curl -fsSL https://raw.githubusercontent.com/Veld0ra/cliente_clound/main/cliente/instalar.sh | bash
#
# Opções (depois de "bash -s --" quando vier pelo curl):
#   --servico          abre a SEMA sozinha na tela (tty1) ao ligar a Raspberry
#   --remover-servico  desfaz o --servico
# Variáveis: SEMA_DIR (padrão ~/sema), SEMA_RAMO (padrão main)
set -euo pipefail

REPO="Veld0ra/cliente_clound"
RAMO="${SEMA_RAMO:-main}"
DEST="${SEMA_DIR:-$HOME/sema}"
BIN="$HOME/.local/bin"
ARQUIVOS=(sema.py sema_tela.py sema_cenas.py sema_api.py requirements.txt .env.example instalar.sh)

verde() { printf '\033[1;32m%s\033[0m\n' "$*"; }
amarelo() { printf '\033[1;33m%s\033[0m\n' "$*"; }
vermelho() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; }
passo() { printf '\n\033[1;36m==>\033[0m %s\n' "$*"; }

SERVICO=""
for arg in "$@"; do
  case "$arg" in
    --servico) SERVICO="instalar" ;;
    --remover-servico) SERVICO="remover" ;;
    *) vermelho "Opção desconhecida: $arg"; exit 1 ;;
  esac
done

if [ "$(id -u)" -eq 0 ]; then
  vermelho "Rode sem sudo, com o seu usuário normal (o script pede sudo quando precisar)."
  exit 1
fi

remover_servico() {
  passo "Removendo o serviço sema.service"
  sudo systemctl disable --now sema.service 2>/dev/null || true
  sudo rm -f /etc/systemd/system/sema.service
  sudo systemctl daemon-reload
  sudo systemctl enable --now getty@tty1.service
  verde "Serviço removido; o login normal voltou para a tela."
}

if [ "$SERVICO" = "remover" ]; then
  remover_servico
  exit 0
fi

# ---------------------------------------------------------------------
passo "Conferindo o Python"
if ! command -v python3 >/dev/null; then
  sudo apt-get update && sudo apt-get install -y python3
fi
python3 - <<'PY' || { vermelho "Precisa de Python 3.9 ou mais novo."; exit 1; }
import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)
PY
if ! python3 -c "import venv, ensurepip" 2>/dev/null; then
  amarelo "Instalando python3-venv (pede a senha do sudo se houver)..."
  sudo apt-get update && sudo apt-get install -y python3-venv
fi
verde "$(python3 --version) ok"

# ---------------------------------------------------------------------
passo "Baixando o cliente"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
ORIGEM=""
# Rodando de dentro de uma cópia do repositório (ex.: depois de scp): usa ela.
AQUI=""
if [ -f "${BASH_SOURCE[0]:-}" ]; then
  AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
if [ -n "$AQUI" ] && [ -f "$AQUI/sema.py" ] && [ -f "$AQUI/sema_api.py" ]; then
  ORIGEM="$AQUI"
  echo "Usando os arquivos de $ORIGEM"
else
  curl -fsSL "https://github.com/$REPO/archive/refs/heads/$RAMO.tar.gz" | tar -xz -C "$TMP"
  ORIGEM="$(find "$TMP" -maxdepth 2 -type d -name cliente | head -n1)"
  [ -n "$ORIGEM" ] || { vermelho "Não achei a pasta cliente/ no ramo $RAMO."; exit 1; }
  echo "Baixado de github.com/$REPO (ramo $RAMO)"
fi

# Se já existe uma pasta com esse nome que não é deste instalador (ex.: o
# cliente antigo), guarda uma cópia em vez de misturar.
if [ -d "$DEST" ] && [ ! -f "$DEST/.sema-cliente" ] && [ -n "$(ls -A "$DEST")" ]; then
  BACKUP="$DEST.antigo-$(date +%Y%m%d-%H%M%S)"
  amarelo "$DEST já existia: movido para $BACKUP"
  mv "$DEST" "$BACKUP"
fi
mkdir -p "$DEST"
for f in "${ARQUIVOS[@]}"; do
  [ "$ORIGEM/$f" -ef "$DEST/$f" ] || cp "$ORIGEM/$f" "$DEST/$f"
done
chmod +x "$DEST/sema.py" "$DEST/instalar.sh"
touch "$DEST/.sema-cliente"
verde "Arquivos em $DEST"

# ---------------------------------------------------------------------
passo "Criando o ambiente virtual (venv)"
if [ ! -x "$DEST/venv/bin/python" ]; then
  python3 -m venv "$DEST/venv"
fi
if grep -qvE '^\s*(#|$)' "$DEST/requirements.txt"; then
  "$DEST/venv/bin/pip" install --quiet --disable-pip-version-check -r "$DEST/requirements.txt"
fi
verde "venv pronto em $DEST/venv"

# ---------------------------------------------------------------------
passo "Configuração (.env)"
if [ ! -f "$DEST/.env" ]; then
  cp "$DEST/.env.example" "$DEST/.env"
  amarelo "Criei $DEST/.env: falta colocar a SEMA_API_KEY (veja no final)."
else
  echo "$DEST/.env já existe: mantido como está."
fi
chmod 600 "$DEST/.env"

# ---------------------------------------------------------------------
passo "Comando 'sema'"
mkdir -p "$BIN"
cat > "$BIN/sema" <<SH
#!/bin/sh
exec "$DEST/venv/bin/python" "$DEST/sema.py" "\$@"
SH
chmod +x "$BIN/sema"
if ! grep -q 'HOME/.local/bin' "$HOME/.bashrc" 2>/dev/null; then
  printf '\n# comando sema\ncase ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH" ;; esac\n' >> "$HOME/.bashrc"
fi
verde "Comando instalado: $BIN/sema"

# ---------------------------------------------------------------------
if [ "$SERVICO" = "instalar" ]; then
  passo "Serviço para abrir a SEMA ao ligar (tela tty1)"
  sudo tee /etc/systemd/system/sema.service >/dev/null <<UNIT
[Unit]
Description=SEMA no terminal da tela (tty1)
After=network-online.target systemd-user-sessions.service
Wants=network-online.target
Conflicts=getty@tty1.service

[Service]
User=$USER
WorkingDirectory=$DEST
Environment=TERM=linux
Environment=PYTHONUNBUFFERED=1
ExecStart=$DEST/venv/bin/python $DEST/sema.py
StandardInput=tty
StandardOutput=tty
StandardError=tty
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload
  sudo systemctl disable getty@tty1.service 2>/dev/null || true
  sudo systemctl enable sema.service
  verde "Serviço ativado. Vale a partir da próxima vez que ligar (ou: sudo systemctl start sema)."
  echo "Para voltar ao login normal na tela:  bash $DEST/instalar.sh --remover-servico"
fi

# ---------------------------------------------------------------------
echo
verde "Instalação concluída."
if ! grep -qE '^SEMA_API_KEY=.+' "$DEST/.env"; then
  echo
  amarelo "Falta um passo: coloque a chave no .env"
  echo "  nano $DEST/.env"
  echo "  (preencha SEMA_API_KEY=, salve com Ctrl+O, Enter, e saia com Ctrl+X)"
fi
echo
echo "Para abrir a SEMA:  sema"
echo "(se o comando não for encontrado agora, saia do ssh e entre de novo)"
