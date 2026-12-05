# SEMA

A SEMA é uma assistente robótica com personalidade, inspirada no K-2SO (Rogue One) e no
TARS (Interstellar). Ela vive numa Raspberry Pi Zero 2 W com um terminal, e o "cérebro"
fica na nuvem:

```
Raspberry Pi (cliente/)  ──HTTPS + X-API-Key──▶  Render (FastAPI)  ──▶  OpenAI (gpt-5-mini)
                                                       │
                                                       └──▶  Neon (Postgres)
```

- **Backend** (raiz deste repositório): FastAPI no Render, OpenAI pela Responses API e Postgres no Neon.
- **Cliente** (`cliente/`): programa de terminal para a Raspberry, só com a biblioteca padrão do Python.

Nenhuma chave fica no código ou no git: tudo vai em variáveis de ambiente (Render) ou no `.env` (Raspberry).

---

## 1. Subir o banco (Neon)

1. Em <https://console.neon.tech>, crie um projeto (região **São Paulo / sa-east-1**, se houver).
2. No painel do projeto, clique em **Connect** e copie a *connection string* como vier (com
   "Connection pooling" ligado; o host termina em `-pooler`):
   `postgresql://usuario:senha@ep-xxxx-pooler.sa-east-1.aws.neon.tech/neondb?sslmode=require`
   Guarde-a: é o `DATABASE_URL` do Render. Opcional: desligue "Connection pooling", copie de novo
   e guarde como `DATABASE_URL_UNPOOLED`; o backend usa essa para criar as tabelas.
3. Abra o **SQL Editor** do Neon e rode, nesta ordem:
   - todo o conteúdo de [`sql/schema.sql`](sql/schema.sql) (cria as tabelas);
   - todo o conteúdo de [`sql/memoria_base.sql`](sql/memoria_base.sql) (características da SEMA;
     revise os textos antes, se quiser).

   Os dois arquivos podem ser rodados de novo sem estragar nada. O backend também confere o
   schema sozinho quando sobe, mas a `memoria_base` só entra rodando o segundo arquivo.

### Alternativa: pelo Neon CLI (no seu computador)

O repositório tem o `neon.ts` do projeto (criado com `neon init`). Com Node instalado, no
PowerShell, dentro de uma cópia do repositório:

```bash
npx neon@latest login
npx neon@latest deploy
npx neon@latest env pull
```

O `login` abre o navegador. O `env pull` grava `DATABASE_URL` e `DATABASE_URL_UNPOOLED` num
`.env` local (que não vai para o git); copie os dois valores para o Render.

### Tabelas

| Tabela | Conteúdo |
|---|---|
| `memoria_base` | Características fixas da SEMA (vão para todo prompt) |
| `usuarios` | Pessoas cadastradas: nome, pronome, o que contaram no cadastro |
| `usuario_fatos` | Fatos aprendidos nas conversas (ex.: "estuda eletrônica no SENAI") |
| `sessoes` | Uma linha por conversa de usuário cadastrado |
| `mensagens` | Cada mensagem, gravada na hora |
| `memoria_diario_v2` | Um resumo curto por conversa encerrada |

Para mudar uma característica depois: edite `sql/memoria_base.sql` e rode de novo no SQL Editor.
A mudança aparece em até 5 minutos, sem reiniciar nada.

---

## 2. Configurar o Render

No serviço do Render (Web Service ligado a este repositório):

| Campo | Valor |
|---|---|
| Branch | `main` |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/` |

Em **Environment → Environment Variables**, crie:

| Variável | Valor |
|---|---|
| `OPENAI_API_KEY` | Sua chave da OpenAI |
| `DATABASE_URL` | A connection string do Neon (passo 1) |
| `DATABASE_URL_UNPOOLED` | Opcional: a string sem pooling (passo 1) |
| `SEMA_API_KEY` | Uma senha longa e aleatória, que a Raspberry vai usar |
| `SEMAP_SUPABASE_URL` | Endereço do Supabase do SEMAP (guia do SENAI) |
| `SEMAP_SUPABASE_KEY` | Chave pública de visitante do SEMAP (anon/publishable) |
| `PYTHON_VERSION` | `3.12.8` (opcional; precisa ser 3.10 ou mais novo) |

Para gerar a `SEMA_API_KEY` (no PowerShell, no terminal da Raspberry ou em qualquer lugar com Python):

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Guarde o valor gerado: ele vai no Render **e** no `.env` da Raspberry. Há outras variáveis
opcionais (modelo, tempo de inatividade, quantidade de memória no prompt) em
[`.env.example`](.env.example).

Depois do deploy, abra `https://SEU-SERVICO.onrender.com/` no navegador: deve aparecer
`{"status":"online"}`. Se o serviço não subir, o log do Render mostra qual variável está faltando.

> O plano grátis do Render dorme após 15 minutos sem uso. A primeira conexão depois disso leva
> até 1 minuto; o cliente avisa na tela enquanto espera.

---

## 3. Usar na Raspberry Pi

### Instalar

Entre na Raspberry (pelo PowerShell do seu computador):

```bash
ssh tars_sema@10.116.89.224
```

Já dentro da Raspberry, rode:

```bash
curl -fsSL https://raw.githubusercontent.com/Veld0ra/cliente_clound/main/cliente/instalar.sh | bash
```

O instalador:
- confere o Python (instala o `python3-venv` se faltar);
- copia o cliente para `~/sema`;
- cria o venv em `~/sema/venv`;
- cria o `~/sema/.env`;
- instala o comando `sema`.

Se já existir uma pasta `~/sema` de outra versão, ela é guardada como `~/sema.antigo-DATA`.
Nada mais no home é apagado.

### Colocar a chave

```bash
nano ~/sema/.env
```

Preencha os dois valores, salve com `Ctrl+O` e `Enter`, e saia com `Ctrl+X`:

```
SEMA_URL=https://SEU-SERVICO.onrender.com
SEMA_API_KEY=a mesma chave do Render
```

### Abrir

```bash
sema
```

Se aparecer "command not found" logo depois de instalar, saia (`exit`) e entre de novo pelo ssh.

### Comandos dentro da conversa

| Comando | O que faz |
|---|---|
| `/voltar` ou `/trocar` | Salva a conversa e volta à tela inicial (menu de usuários) |
| `/sair` | Salva a conversa e fecha (`Ctrl+C` e `Ctrl+D` também) |
| `/rosto` e `/sem rosto` | Mostra e tira o rosto da SEMA (começa sem) |
| `/limpar` | Limpa a tela |
| `/ajuda` | Mostra os comandos |
| `reboot` e `desligar` | Reinicia e desliga a Raspberry (não aparecem no `/ajuda`) |

### Modo exposição: abrir no login e fechar só com comando secreto

```bash
sema --abrir-no-login
```

Pede um comando secreto (fica só no `.env` da Raspberry e não aparece no `/ajuda`). A partir daí a
SEMA abre sozinha em todo login, e `/sair`, `Ctrl+C` e `Ctrl+D` não fecham mais: só o comando
secreto leva ao terminal. Para desfazer: `sema --nao-abrir-no-login`. Se esquecer o comando, rode
do seu computador `ssh -t sema-casa ".local/bin/sema --nao-abrir-no-login"`.
Não use junto com o `--servico` abaixo.

Depois de 2 minutos sem ninguém digitar, a conversa é encerrada e a SEMA dorme na tela. Qualquer tecla
acorda e volta ao menu. Enquanto está aberta, ela chama o servidor a cada 10 minutos para ele não dormir.

### Abrir sozinha ao ligar (opcional)

Para a SEMA aparecer direto na tela ligada à Raspberry (tty1), no lugar do login:

```bash
bash ~/sema/instalar.sh --servico
```

Ao sair (`/sair`), ela volta ao menu sozinha. O ssh continua funcionando normalmente, e
`Ctrl+Alt+F2` na tela da Raspberry abre um login comum. Para desfazer:

```bash
bash ~/sema/instalar.sh --remover-servico
```

### Atualizar

Rode o mesmo `curl … | bash` da instalação. O `.env` é mantido.

---

## Como a memória funciona

- **Usuário cadastrado**: cada mensagem é gravada no banco na hora. Quando a conversa termina
  (`/sair`, `/trocar` ou 10 minutos parada), o backend pede à IA um **resumo curto** (vai para o
  diário) e os **fatos novos** sobre a pessoa (vão para o perfil). A IA também pode apagar fatos
  que ficaram desatualizados.
- **Visitante**: nada é gravado; a conversa some quando termina.
- **O que vai para a IA a cada resposta**:
  - a personalidade (`instrucoes.py`) e as características (`memoria_base`);
  - data e hora de São Paulo;
  - o perfil da pessoa;
  - os 5 últimos resumos;
  - as 20 mensagens mais recentes da conversa atual.
- **Privacidade**:
  - as conversas não aparecem nos logs do Render;
  - a OpenAI é chamada com `store=False`, então não guarda as conversas.

---

## API (para referência)

Todas as rotas, menos `GET /`, exigem o header `X-API-Key`.

| Rota | Corpo | Resposta |
|---|---|---|
| `GET /` | — | `{"status": "online"}` |
| `GET /usuarios` | — | `[{"id", "nome", "pronome"}]` |
| `POST /usuarios` | `{"nome", "pronome", "memoria"}` | 201 com o usuário; 409 se o nome já existe |
| `POST /sessoes` | `{"usuario_id": 1}` ou `{"visitante": true}` | 201 `{"session_id", ...}` |
| `POST /chat` | `{"session_id", "texto"}` | `{"resposta", "humor", "encerrada"}` |
| `POST /sessoes/{id}/encerrar` | `{"motivo": "sair" \| "trocar_usuario"}` | `{"status"}` |

Erros: `401` chave errada, `404` sessão/usuário inexistente (ou sessão expirada), `409` conflito,
`413` mensagem longa demais, `422` dados inválidos, `502/503/504` problema com a IA ou o banco.

---

## Desenvolvimento

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements-dev.txt
```

Rodar o servidor localmente: copie `.env.example` para `.env`, preencha e carregue as variáveis
no terminal. Depois:

```bash
uvicorn main:app --reload
```

Testes (precisam de um Postgres **de teste**; as tabelas são esvaziadas):

```bash
TEST_DATABASE_URL=postgresql://... pytest
```

### Arquivos

| Arquivo | Papel |
|---|---|
| `main.py` | Rotas de sessão e chat, tratamento de erros, tarefas de fundo |
| `inicializacao.py` | Rotas de usuários |
| `instrucoes.py` | Personalidade da SEMA |
| `memoria.py` | Monta o contexto (perfil, resumos, data e hora) |
| `processamento.py` | Resumo do diário e fatos do perfil ao fim da sessão |
| `sessoes.py` | Sessões por `session_id` |
| `llm.py` | Chamadas à OpenAI (e o loop das buscas) |
| `humor.py` | Expressão do rosto da SEMA em cada resposta |
| `semap.py` | Buscas no SEMAP: salas, professores, setores e blocos do SENAI |
| `db.py` | Pool de conexões |
| `config.py` | Variáveis de ambiente |
| `seguranca.py` | Validação do `X-API-Key` |
| `sql/` | Schema e características iniciais |
| `cliente/` | Cliente da Raspberry e instalador |
