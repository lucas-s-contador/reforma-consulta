# Lucas Souza • Consulta IBS/CBS & ICMS (Flet web)

Rodar local:  `pip install -r requirements.txt && python main.py`  → http://localhost:8550

Render (Web Service): Build `pip install -r requirements.txt` · Start `python main.py`
Env: `FLET_FORCE_WEB_SERVER=true` (o Render já define `PORT`). Ou use o `render.yaml`.

- Manual de uso: botão "?" no cabeçalho do app (texto em `MANUAL_USO`, topo do `main.py`).
- **Somente consulta**: ninguém edita, exclui, adiciona nem importa. Só a exportação para Excel fica disponível.
- Para alterar a base: edite o `db_lucas_souza.json` e faça novo deploy. (Se quiser a tela de edição de volta, mude `EDITAVEL = True` no topo do `main.py` e rode só localmente.)
- Carimbo/contato: dicionário `CARIMBO` no topo do `main.py`. Imagens em `assets/` (`favicon.png` vira o ícone da aba).
