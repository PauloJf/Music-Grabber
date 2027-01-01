# Music Grabber

- Antes de mexer numa área, lê `docs/referencia.md`; antes de mexer no `frontend/`, lê `docs/ui.md`.
- Mantém o repositório privado.
- Nunca importes o BPM Tagger nem partilhes a base de dados com ele.
- Não mexas no repositório do BPM Tagger a partir daqui.
- Nos testes, não uses a rede nem credenciais reais.
- Nunca mostres nem registes segredos.
- Não cries releases nem os segredos do Docker Hub: uma release publica a imagem.
- Põe cada função nova primeiro em `ops.py`, com teste.
- Cada variável nova vai para `docker-compose.yml`, `.env.example` e README.
- Se mudar algo visível, atualiza o `CHANGELOG.md`.
- Para instalar, corre `pip install -r requirements-dev.txt` e depois `pip install -r requirements-pillow.txt`.
