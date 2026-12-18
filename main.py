import flet as ft
from bs4 import BeautifulSoup
import os
import io
import base64
import json
import re
import time
import uuid
import shutil
import asyncio
import inspect
import pandas as pd
import threading
import warnings
import urllib.request
import urllib.error
import traceback

# --- COMPATIBILIDADE FLET 1.0+ ---
if not hasattr(ft, "ElevatedButton"):
    ft.ElevatedButton = ft.Button

# --- CONFIGURAÇÕES ---
warnings.simplefilter("ignore")
ARQUIVO_DB = "db_lucas_souza.json"

# --- CONFIGURAÇÕES WEB ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")      # ícone, favicon (servidos pelo Flet)
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")     # arquivos enviados pelo navegador (temporários)
DOWNLOAD_DIR = os.path.join(ASSETS_DIR, "downloads")  # fallback de download por link (temporário)
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Versão web = SOMENTE CONSULTA (sem editar, excluir, adicionar ou importar).
# Não há chave por variável de ambiente: para editar, altere EDITAVEL no código (True) e rode localmente.
EDITAVEL = False
MODO_SERVIDOR = False   # só tem efeito com EDITAVEL = True: True grava no db_lucas_souza.json do servidor
_LOCK_DB = threading.Lock()

# --- ALERTAS DE DESTINAÇÃO (benefícios que dependem do uso do produto) ---
# chave = código da classificação; aparece ao buscar itens dessa classificação e dentro dela.
ALERTAS_DESTINACAO = {
    "200038": {
        "titulo": "Atenção: a redução de 60% só vale para uso como insumo agropecuário/aquícola",
        "anexo": "Anexo IX da LC 214/2025 — insumos agropecuários e aquícolas (classificação 200038).",
        "texto": (
            "A redução de 60% (CBS e IBS) aplica-se somente ao fornecimento destinado a uso como insumo "
            "agropecuário ou aquícola, conforme a descrição do item no Anexo IX. "
            "Destinação diversa pode ter outra tributação — por exemplo, inseticidas de uso doméstico "
            "não são insumo agropecuário e podem ser tributados pela alíquota padrão. "
            "Confirme a destinação e o enquadramento antes de emitir o documento."
        ),
        "curto": "Redução de 60% só para destinação como insumo agropecuário/aquícola; destinação diversa "
                 "(ex.: inseticidas domésticos) pode ter outra tributação.",
    },
}


def _norm_ncm(texto):
    return str(texto).replace(".", "").replace(" ", "").replace("-", "").strip()


def cobertura_ncm(cls, termo_norm, min_digitos=2):
    """NCM cadastrado costuma ser um prefixo (capítulo/posição/subposição) que cobre vários NCMs de 8 dígitos.
    Retorna (maior_prefixo_em_digitos, linhas_que_cobrem); (0, []) se não cobre.
    Respeita as exceções cadastradas (NCM buscado dentro de uma exceção não é coberto)."""
    if not termo_norm or not termo_norm.isdigit() or len(termo_norm) < 4:
        return 0, []
    d = cls.get("detalhes", {})
    excecoes = [(_norm_ncm(r[0]), _norm_ncm(r[1])) for r in d.get("excecoes", []) if len(r) > 1]
    melhor, linhas = 0, []
    for linha in d.get("ncms", []):
        if not linha:
            continue
        cod = _norm_ncm(linha[0])
        if len(cod) < min_digitos or not cod.isdigit() or not termo_norm.startswith(cod):
            continue
        if any(exc and termo_norm.startswith(exc) and (cod.startswith(apl) or apl.startswith(cod))
               for apl, exc in excecoes):
            continue
        linhas.append(linha)
        melhor = max(melhor, len(cod))
    return melhor, linhas


# --- MANUAL DE USO (aparece no botão "?" do cabeçalho) ---
MANUAL_USO = [
    ("Para que serve", [
        "Consulta de CST e classificações tributárias do IBS/CBS (LC 214/2025) e das situações tributárias do ICMS (CST e CSOSN), com estimativa de alíquotas por ano.",
        "Esta versão é somente consulta: não é possível editar, excluir ou importar dados.",
    ]),
    ("1. Buscar", [
        "Digite na caixa de busca um NCM (com ou sem pontos, a partir de 4 dígitos), um código de CST/classificação ou uma palavra da descrição.",
        "A busca roda sozinha, logo após você parar de digitar.",
        "NCM com regra específica: aparecem só os enquadramentos em que ele consta. Se houver mais de um, um quadro roxo resume cada enquadramento com a redução e as alíquotas.",
        "A lei muitas vezes lista o NCM só pelo capítulo, posição ou subposição (ex.: 3808). Nesse caso, a busca por um NCM de 8 dígitos (ex.: 3808.91.99) encontra a classificação que o contém, respeitando as exceções cadastradas.",
        "NCM completo (8 dígitos) sem regra específica: o sistema mostra Tributação integral (CST 000 / 000001) e consulta a descrição oficial do produto na BrasilAPI (precisa de internet).",
    ]),
    ("2. Filtros (aba IBS / CBS)", [
        "Ano / Vigência: muda as alíquotas estimadas de CBS, IBS estadual e IBS municipal conforme o cronograma de transição (2026 a 2033).",
        "Tipo de Operação: Remessa, Bonificação, Brinde, Doação, Transferência, Devolução, Demonstração e Exportação são tratadas como não incidência (0,00%), independentemente do NCM.",
        "Destinatário: ao escolher Órgão Público, aplica-se o redutor de 37,90% quando ele for maior que a redução do próprio item.",
        "Os filtros combinam com a busca por texto. Use \"Limpar filtros\" para voltar ao padrão (2027, Todas, Todos).",
    ]),
    ("3. Ler o resultado", [
        "Cada pasta é um CST. Clique para abrir e ver as classificações; clique numa classificação para ver as abas NCM, Exceção, Redução aplicada e Base legal (o número é a quantidade de registros).",
        "A etiqueta de cada classificação mostra CBS, IBS Est., IBS Mun. e Total. Verde = 0,00% (não incidência/isento); lilás = com redução; amarelo = alíquota integral.",
        "O quadro laranja \"Exceção cadastrada\" lista NCMs que fogem da regra daquela classificação. Confira antes de usar o enquadramento.",
        "Quadro amarelo \"Atenção\": avisa quando o benefício depende da destinação do produto. Ex.: Anexo IX (insumos agropecuários, classificação 200038) — a redução de 60% só vale para uso como insumo agropecuário/aquícola; destinação diversa (ex.: inseticidas domésticos) pode ter outra tributação.",
        "São exibidos até 80 itens por vez; refine a busca para ver os demais.",
    ]),
    ("4. Aba ICMS (CST / CSOSN)", [
        "Clique em \"ICMS (CST / CSOSN)\" no topo. Busque por código (ex.: 60, 500) ou texto (ex.: ST, isenta) e filtre por regime: CST (Normal) ou CSOSN (Simples Nacional).",
    ]),
    ("5. Exportar para Excel", [
        "O botão da planilha baixa um arquivo .xlsx com as abas CSTs, Classificacoes e NCMs, mais a aba Carimbo com o contato.",
    ]),
    ("Importante", [
        "As alíquotas são estimativas de referência do cronograma de transição, não valores oficiais de apuração. Confirme na legislação e no leiaute da NF-e antes de emitir documentos.",
        "Dúvidas ou sugestões: use os dados de Suporte / Contato no rodapé.",
    ]),
]

# --- CARIMBO (logo + dados de contato) ---
CARIMBO = {
    "nome": "Lucas Souza",
    "area": "Ciências Contábeis",
    "email": "Lucassouza2803@outlook.com",
    "telefone": "(75) 99814-0357",
    "whatsapp": "5575998140357",   # só dígitos, com DDI+DDD (link wa.me)
    "logo": "icone.png",           # arquivo dentro de assets/ (usado no Excel e como favicon)
    "logo_web": "logo-128.png",    # versão leve embutida na página (base64)
}


def _carregar_logo_b64():
    try:
        with open(os.path.join(ASSETS_DIR, CARIMBO["logo_web"]), "rb") as fh:
            return base64.b64encode(fh.read()).decode("ascii")
    except Exception:
        traceback.print_exc()
        return ""


LOGO_B64 = _carregar_logo_b64()


def criar_logo(tamanho):
    """Logo circular. Embutido em base64 (não depende de /assets); cai para o arquivo se preciso."""
    try:
        img = ft.Image(src_base64=LOGO_B64, width=tamanho, height=tamanho)
    except TypeError:
        img = ft.Image(src=CARIMBO["logo"], width=tamanho, height=tamanho)
    return ft.Container(content=img, width=tamanho, height=tamanho, border_radius=tamanho / 2)

# Paleta Minimalista Lilás
COR_FUNDO = "#0f0f17"
COR_SUPERFICIE = "#171724"
COR_CARD = "#1d1b2b"
COR_BORDA = "#2e2a42"
COR_LILAS = "#b388ff"
COR_LILAS_ESCURO = "#6a3de8"
COR_LILAS_SUAVE = "#d1c4e9"
COR_TEXTO = "#f3f2f7"
COR_TEXTO_SEC = "#9e9ab3"
COR_ALERTA_BG = "#231c33"
COR_ALERTA_BORDA = "#b388ff"
COR_AVISO_BG = "#261f18"
COR_AVISO_BORDA = "#ffb74d"

# Cache simples em memória para evitar chamadas repetidas à BrasilAPI
CACHE_NCM_API = {}

# CSTs que NÃO têm imposto (alíquota sempre 0,00%)
CSTS_ZERO_IMPOSTO = {"400", "410", "510", "550", "620"}

# Operações sem incidência (independente do NCM)
OPERACOES_NAO_INCIDENCIA = {
    "Remessa", "Bonificação", "Brinde", "Doação",
    "Transferência", "Devolução", "Demonstração", "Exportação"
}

# Redutor específico para compras governamentais / Órgão Público (LC 214/2025)
REDUTOR_ORGAO_PUBLICO = 37.90

# Cronograma estimado de transição CBS / IBS Estadual / IBS Municipal (LC 214/2025)
ALIQUOTAS_POR_ANO = {
    "2026": {"cbs": 0.90, "ibs_est": 0.05, "ibs_mun": 0.05, "obs": "Ano-teste (compensável)"},
    "2027": {"cbs": 10.40, "ibs_est": 0.05, "ibs_mun": 0.05, "obs": "CBS 10,5% - 0,10 + IBS (0,05 est. + 0,05 mun.)"},
    "2028": {"cbs": 10.40, "ibs_est": 0.05, "ibs_mun": 0.05, "obs": "CBS 10,5% - 0,10 + IBS (0,05 est. + 0,05 mun.)"},
    "2029": {"cbs": 8.80, "ibs_est": 0.885, "ibs_mun": 0.885, "obs": "Transição IBS (10% do IBS)"},
    "2030": {"cbs": 8.80, "ibs_est": 1.77, "ibs_mun": 1.77, "obs": "Transição IBS (20% do IBS)"},
    "2031": {"cbs": 8.80, "ibs_est": 2.655, "ibs_mun": 2.655, "obs": "Transição IBS (30% do IBS)"},
    "2032": {"cbs": 8.80, "ibs_est": 3.54, "ibs_mun": 3.54, "obs": "Transição IBS (40% do IBS)"},
    "2033": {"cbs": 8.80, "ibs_est": 8.85, "ibs_mun": 8.85, "obs": "Regime pleno (estimado)"},
}

# Palavras-chave para filtros da LC 214/2025 (Tipo de Operação e Destinatário)
FILTRO_OPERACOES = {
    "Todas": [],
    "Venda": ["venda", "fornecimento", "alienação", "comercialização", "operação onerosa"],
    "Compra": ["compra", "aquisição", "entrada"],
    "Remessa": ["remessa", "envio", "consignação", "comodato"],
    "Bonificação": ["bonificação", "bonificações", "bonificada"],
    "Brinde": ["brinde", "brindes", "amostra grátis", "amostra gratis"],
    "Doação": ["doação", "doações", "gratuita", "não onerosa", "nao onerosa"],
    "Transferência": ["transferência", "transferencia", "entre estabelecimentos"],
    "Devolução": ["devolução", "devolucao", "retorno"],
    "Demonstração": ["demonstração", "demonstracao", "mostruário"],
    "Exportação": ["exportação", "exportacao", "exterior"],
    "Importação": ["importação", "importacao"],
}

FILTRO_DESTINATARIOS = {
    "Todos": [],
    "Pessoa Física / Consumidor Final": ["pessoa física", "pessoa fisica", "consumidor final", "não contribuinte", "nao contribuinte", "cesta básica", "cashback"],
    "Pessoa Jurídica": ["pessoa jurídica", "pessoa juridica", "contribuinte", "empresa"],
    "Produtor Rural": ["produtor rural", "agropecuári", "agrícola", "agricola", "insumo agropecuário"],
    "Órgão Público": ["órgão público", "orgao publico", "administração pública", "administracao publica", "união", "estados", "municípios", "autarquia", "fundação pública", "gov"],
    "Entidade Beneficente / Imune": ["entidade", "beneficente", "imune", "imunidade", "sem fins lucrativos", "assistência social", "educação", "saúde"],
    "Zona Franca / ALC": ["zona franca", "zfm", "área de livre comércio", "alc", "manaus"],
    "Exterior": ["exterior", "exportação", "residente no exterior"],
}

# Base de Situação Tributária ICMS (CST Regime Normal & CSOSN Simples Nacional)
BASE_ICMS = [
    # --- CST (Regime Normal) ---
    {"codigo": "00", "regime": "CST (Normal)", "titulo": "Tributada integralmente", "obs": "Incide ICMS normal com alíquota cheia interna ou interestadual."},
    {"codigo": "10", "regime": "CST (Normal)", "titulo": "Tributada e com cobrança do ICMS por ST", "obs": "Operação própria tributada + retenção do ICMS por Substituição Tributária."},
    {"codigo": "20", "regime": "CST (Normal)", "titulo": "Com redução de base de cálculo", "obs": "Alíquota aplicada sobre base de cálculo reduzida conforme convênio/decreto estadual."},
    {"codigo": "30", "regime": "CST (Normal)", "titulo": "Isenta ou não tributada e com cobrança do ICMS por ST", "obs": "Operação própria isenta/não tributada, mas com retenção de ICMS-ST."},
    {"codigo": "40", "regime": "CST (Normal)", "titulo": "Isenta", "obs": "Operação isenta de ICMS conforme legislação estadual."},
    {"codigo": "41", "regime": "CST (Normal)", "titulo": "Não tributada", "obs": "Não incidência do ICMS (ex.: remessas específicas, exportação, etc.)."},
    {"codigo": "50", "regime": "CST (Normal)", "titulo": "Suspensão", "obs": "Imposto suspenso, condicionado ao retorno ou evento futuro."},
    {"codigo": "51", "regime": "CST (Normal)", "titulo": "Diferimento", "obs": "Recolhimento do ICMS postergado para etapa posterior da cadeia."},
    {"codigo": "60", "regime": "CST (Normal)", "titulo": "ICMS cobrado anteriormente por ST", "obs": "Revenda de mercadoria cuja ST já foi retida na entrada (substituído)."},
    {"codigo": "70", "regime": "CST (Normal)", "titulo": "Com redução de BC e cobrança do ICMS por ST", "obs": "Base de cálculo reduzida na operação própria + retenção de ST."},
    {"codigo": "90", "regime": "CST (Normal)", "titulo": "Outras", "obs": "Situações residuais não enquadradas nos demais CSTs."},

    # --- CSOSN (Simples Nacional) ---
    {"codigo": "101", "regime": "CSOSN (Simples)", "titulo": "Tributada pelo Simples Nacional com permissão de crédito", "obs": "Permite aproveitamento de crédito de ICMS pelo destinatário (art. 23 LC 123/2006)."},
    {"codigo": "102", "regime": "CSOSN (Simples)", "titulo": "Tributada pelo Simples Nacional sem permissão de crédito", "obs": "Mais comum para venda a consumidor final ou operação sem destaque de crédito."},
    {"codigo": "103", "regime": "CSOSN (Simples)", "titulo": "Isenção do ICMS no Simples Nacional para faixa de receita bruta", "obs": "Aplicável quando o Estado concede isenção para determinada faixa do Simples."},
    {"codigo": "201", "regime": "CSOSN (Simples)", "titulo": "Tributada com permissão de crédito e com cobrança do ICMS por ST", "obs": "Permite crédito + retenção de ICMS-ST."},
    {"codigo": "202", "regime": "CSOSN (Simples)", "titulo": "Tributada sem permissão de crédito e com cobrança do ICMS por ST", "obs": "Sem permissão de crédito + retenção de ICMS-ST."},
    {"codigo": "203", "regime": "CSOSN (Simples)", "titulo": "Isenção para faixa de receita bruta e com cobrança do ICMS por ST", "obs": "Isento na faixa do Simples, mas com cobrança de ICMS-ST."},
    {"codigo": "300", "regime": "CSOSN (Simples)", "titulo": "Imune", "obs": "Operações abrangidas por imunidade tributária (ex.: livros, jornais, periódicos)."},
    {"codigo": "400", "regime": "CSOSN (Simples)", "titulo": "Não tributada pelo Simples Nacional", "obs": "Operações sem incidência de ICMS (ex.: remessas, devoluções, etc.)."},
    {"codigo": "500", "regime": "CSOSN (Simples)", "titulo": "ICMS cobrado anteriormente por ST ou por antecipação", "obs": "Revenda de mercadoria já tributada por ST/antecipação (substituído)."},
    {"codigo": "900", "regime": "CSOSN (Simples)", "titulo": "Outros", "obs": "Demais operações (ex.: devoluções com destaque de imposto em campos próprios)."},
]


# =============================================================================
# --- CONSULTA API EXTERNA (BRASILAPI) ---
# =============================================================================

def consultar_ncm_brasilapi(ncm_normalizado, somente_cache=False):
    """Consulta a descrição oficial do NCM (8 dígitos) na BrasilAPI (rede só com somente_cache=False)."""
    if ncm_normalizado in CACHE_NCM_API:
        return CACHE_NCM_API[ncm_normalizado]
    if somente_cache:
        return None

    url = f"https://brasilapi.com.br/api/ncm/v1/{ncm_normalizado}"
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'SistemaLucasSouza/1.0'})
        with urllib.request.urlopen(req, timeout=4) as response:
            if response.status == 200:
                dados = json.loads(response.read().decode('utf-8'))
                descricao = dados.get("descricao", "")
                CACHE_NCM_API[ncm_normalizado] = descricao
                return descricao
    except urllib.error.HTTPError as e:
        if e.code == 404:
            CACHE_NCM_API[ncm_normalizado] = "NÃO_ENCONTRADO"
            return "NÃO_ENCONTRADO"
    except Exception:
        pass
    return None  # Erro de conexão, timeout ou offline


# =============================================================================
# --- BACKEND (Lógica de Dados e Arquivos) ---
# =============================================================================

def limpar_texto(texto):
    return " ".join(str(texto).split()) if texto else ""


def _caminho_db():
    return os.path.join(BASE_DIR, ARQUIVO_DB)


def salvar_dados_json(dados):
    """Grava a base no servidor (somente no modo SALVAR_NO_SERVIDOR=1). Escrita atômica."""
    try:
        with _LOCK_DB:
            tmp = _caminho_db() + ".tmp"
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(dados, f, indent=4, ensure_ascii=False)
            os.replace(tmp, _caminho_db())
        return True
    except Exception as e:
        print(f"Erro ao salvar JSON: {e}")
        return False


def carregar_dados_json():
    """Lê a base do servidor. Cada sessão recebe a sua própria cópia."""
    caminho = _caminho_db()
    if os.path.exists(caminho):
        try:
            with _LOCK_DB:
                with open(caminho, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            print(f"Erro ao ler {caminho}: {e}")
    return []


def dados_para_bytes(dados):
    return json.dumps(dados, indent=4, ensure_ascii=False).encode("utf-8")


def mesclar_dados(dados_existentes, novos_dados):
    count = 0
    for novo in novos_dados:
        existente = next((x for x in dados_existentes if x["codigo"] == novo["codigo"]), None)
        if not existente:
            dados_existentes.append(novo)
            count += 1
        else:
            if not existente.get("descricao") and novo.get("descricao"):
                existente["descricao"] = novo["descricao"]
            for n_cls in novo["classificacoes"]:
                e_cls = next((x for x in existente["classificacoes"] if x["codigo"] == n_cls["codigo"]), None)
                if not e_cls:
                    existente["classificacoes"].append(n_cls)
                    count += 1
                else:
                    for k, v in n_cls.get("detalhes", {}).items():
                        atual = e_cls.get("detalhes", {}).setdefault(k, [])
                        for item in v:
                            if item not in atual:
                                atual.append(item)
    return count


def gerar_excel_bytes(dados):
    """Gera o relatório em memória (bytes .xlsx) com uma aba final de carimbo/contato."""
    if not dados:
        return None
    try:
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine='xlsxwriter') as writer:
            rows_cst, rows_cls, rows_ncm = [], [], []
            for cst in dados:
                rows_cst.append({'CST': cst['codigo'], 'Desc': cst.get('descricao', '')})
                for cls in cst.get('classificacoes', []):
                    rows_cls.append({'Pai': cst['codigo'], 'Cod': cls['codigo'], 'Desc': cls.get('descricao', '')})
                    for n in cls.get('detalhes', {}).get('ncms', []):
                        ncm_code = n[0] if isinstance(n, (list, tuple)) and len(n) > 0 else ''
                        rows_ncm.append({'Cod': cls['codigo'], 'NCM': ncm_code})

            if rows_cst:
                pd.DataFrame(rows_cst).to_excel(writer, sheet_name='CSTs', index=False)
            if rows_cls:
                pd.DataFrame(rows_cls).to_excel(writer, sheet_name='Classificacoes', index=False)
            if rows_ncm:
                pd.DataFrame(rows_ncm).to_excel(writer, sheet_name='NCMs', index=False)

            # Aba do carimbo
            wb = writer.book
            ws = wb.add_worksheet('Carimbo')
            logo = os.path.join(ASSETS_DIR, CARIMBO["logo"])
            if os.path.exists(logo):
                ws.insert_image('B2', logo, {'x_scale': 0.55, 'y_scale': 0.55, 'object_position': 2})
            f_nome = wb.add_format({'bold': True, 'font_size': 16, 'font_color': '#6a3de8'})
            f_sub = wb.add_format({'font_size': 11, 'font_color': '#555555'})
            f_tit = wb.add_format({'bold': True, 'font_size': 11, 'font_color': '#6a3de8'})
            ws.set_column('A:A', 3)
            ws.set_column('B:B', 28)
            ws.set_column('C:C', 42)
            ws.write('C3', CARIMBO["nome"], f_nome)
            ws.write('C4', CARIMBO["area"], f_sub)
            ws.write('C6', 'Suporte / Contato', f_tit)
            ws.write('C7', CARIMBO["email"])
            ws.write('C8', CARIMBO["telefone"])
            ws.write('C10', time.strftime('Gerado em %d/%m/%Y %H:%M'), f_sub)
        return buf.getvalue()
    except Exception as e:
        print(f"Erro ao gerar Excel: {e}")
        return None


def processar_html(path):
    if not path:
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            soup = BeautifulSoup(f, 'lxml')
    except Exception:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                soup = BeautifulSoup(f, 'html.parser')
        except Exception:
            return []

    dados = []
    table = None
    for t in soup.find_all('table'):
        if any('Tributos' in h.text for h in t.find_all('th')):
            table = t
            break

    if not table:
        return []

    cst = None
    for row in table.find('tbody').find_all('tr', recursive=False):
        cols = row.find_all('td', recursive=False)
        if len(cols) > 4:
            cst = {
                "codigo": limpar_texto(cols[1].text),
                "descricao": limpar_texto(cols[2].text),
                "tributos": limpar_texto(cols[3].text),
                "inicio": limpar_texto(cols[4].text) or "01/01/2027",
                "classificacoes": []
            }
            dados.append(cst)
        elif cst and row.find('table'):
            for sub in row.find('table').find('tbody').find_all('tr', recursive=False):
                scols = sub.find_all('td', recursive=False)
                if len(scols) > 4:
                    cls = {
                        "codigo": limpar_texto(scols[1].text),
                        "descricao": limpar_texto(scols[2].text),
                        "aplicacao": limpar_texto(scols[4].text),
                        "detalhes": {"ncms": [], "nbs": [], "reducoes": [], "fundamentacao": [], "excecoes": []}
                    }
                    cst["classificacoes"].append(cls)
                elif 'cls' in locals() and cls:
                    for t_det in sub.find_all('table'):
                        h_det = [x.text.strip() for x in t_det.find_all('th')]
                        target = None
                        h_str = str(h_det)
                        if any('NBS' in h for h in h_det):
                            target = cls["detalhes"]["nbs"]
                        elif any('NCM' in h for h in h_det) and 'Anexo' in h_str:
                            target = cls["detalhes"]["ncms"]
                        elif 'Redução' in h_str:
                            target = cls["detalhes"]["reducoes"]
                        elif 'Referência' in h_str:
                            target = cls["detalhes"]["fundamentacao"]
                        elif 'Exceção' in h_str:
                            target = cls["detalhes"]["excecoes"]

                        if target is not None:
                            for r_det in t_det.find('tbody').find_all('tr'):
                                d_cols = [limpar_texto(c.text) for c in r_det.find_all('td')]
                                if d_cols:
                                    target.append(d_cols)
    return dados


def _expandido(e):
    """Estado (aberto/fechado) de um ExpansionTile após o clique do usuário."""
    dado = getattr(e, "data", None)
    if isinstance(dado, bool):
        return dado
    if isinstance(dado, str) and dado.lower() in ("true", "false"):
        return dado.lower() == "true"
    return bool(getattr(e.control, "expanded", False))


def formatar_pct_br(valor):
    return f"{valor:.2f}%".replace(".", ",")


def extrair_percentual_reducao(cls):
    """Retorna o percentual de redução (0.0 a 100.0) da classificação."""
    d = cls.get("detalhes", {}) if cls else {}
    reducoes = d.get("reducoes", [])
    if reducoes and len(reducoes[0]) >= 2:
        bruto = str(reducoes[0][1]).strip().replace("%", "").replace(",", ".")
        try:
            val = float(bruto)
            return max(0.0, min(100.0, val))
        except ValueError:
            pass

    desc = str(cls.get("descricao", "")) if cls else ""
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*%', desc)
    if m:
        try:
            val = float(m.group(1).replace(",", "."))
            return max(0.0, min(100.0, val))
        except ValueError:
            pass
    return 0.0


def calcular_aliquotas_estimadas(cls, ano, cst_codigo="", operacao="Todas", destinatario="Todos"):
    """Calcula CBS, IBS Est., IBS Mun. e Total já considerando CST 410 (0%), operações sem incidência e redutor Órgão Público (37,90%)."""
    base = ALIQUOTAS_POR_ANO.get(str(ano), ALIQUOTAS_POR_ANO["2027"])

    # CST 410 (Imunidade e não incidência) e operações sem incidência sempre zeram o imposto
    if str(cst_codigo).strip() in CSTS_ZERO_IMPOSTO or operacao in OPERACOES_NAO_INCIDENCIA:
        return 0.0, 0.0, 0.0, 0.0, 100.0

    red = extrair_percentual_reducao(cls)

    # Aplica o redutor específico de Órgão Público (37,90%) quando maior que a redução do item
    if destinatario == "Órgão Público" and red < REDUTOR_ORGAO_PUBLICO:
        red = REDUTOR_ORGAO_PUBLICO

    fator = 1.0 - (red / 100.0)
    cbs = base["cbs"] * fator
    ibs_est = base["ibs_est"] * fator
    ibs_mun = base["ibs_mun"] * fator
    total = cbs + ibs_est + ibs_mun
    return cbs, ibs_est, ibs_mun, total, red


# =============================================================================
# --- FRONTEND (Interface Flet Minimalista) ---
# =============================================================================

def main(page: ft.Page):
    page.title = "Lucas Souza • Consulta IBS/CBS & ICMS"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = COR_FUNDO
    page.padding = ft.Padding.symmetric(horizontal=24, vertical=16)

    busca_versao = [0]
    dados_globais = []
    dados_view = []

    modo_tributacao_integral = [False]
    descricao_ncm_api = [None]
    matches_multiplos = []  # Guarda [(cst_codigo, cls_dict)] quando há >1 match

    estado_expansao = {
        'csts': set(),
        'classificacoes': set()
    }

    lista_csts = ft.Column(scroll=ft.ScrollMode.AUTO, expand=True, spacing=10)
    lista_icms = ft.Column(scroll=ft.ScrollMode.AUTO, expand=True, spacing=8, visible=False)
    lbl_resumo_ano = ft.Text("", size=11, color=COR_LILAS_SUAVE, italic=True)

    style_lilas = ft.ButtonStyle(
        bgcolor=COR_LILAS_ESCURO,
        color="white",
        shape=ft.RoundedRectangleBorder(radius=8),
    )
    style_sutil = ft.ButtonStyle(
        bgcolor=COR_CARD,
        color=COR_LILAS_SUAVE,
        side=ft.BorderSide(1, COR_BORDA),
        shape=ft.RoundedRectangleBorder(radius=8),
    )

    # --- LÓGICA DE BUSCA E FILTROS (LC 214/2025) ---

    def normalizar_ncm(texto):
        return str(texto).replace(".", "").replace(" ", "").strip()

    def texto_completo_classificacao(cst, cls):
        partes = [
            str(cst.get("descricao", "")),
            str(cls.get("descricao", "")),
            str(cls.get("aplicacao", "")),
        ]
        d = cls.get("detalhes", {})
        for chave in ["fundamentacao", "excecoes", "reducoes"]:
            for linha in d.get(chave, []):
                partes.append(" ".join(str(c) for c in linha))
        return " ".join(partes).lower()

    def combina_filtros_lc(cst, cls, op_sel, dest_sel):
        kws_op = FILTRO_OPERACOES.get(op_sel, [])
        kws_dest = FILTRO_DESTINATARIOS.get(dest_sel, [])

        if not kws_op and not kws_dest:
            return True

        texto = texto_completo_classificacao(cst, cls)
        ok_op = True if not kws_op else any(k in texto for k in kws_op)
        ok_dest = True if not kws_dest else any(k in texto for k in kws_dest)
        return ok_op and ok_dest

    def linha_combina_busca(chave, linha, termo_lower, termo_normalizado):
        if not termo_lower:
            return True
        if chave in ['ncms', 'nbs', 'excecoes'] and linha:
            codigo_norm = normalizar_ncm(linha[0])
            if termo_normalizado and (codigo_norm == termo_normalizado or termo_normalizado in codigo_norm):
                return True
            if (chave == 'ncms' and termo_normalizado.isdigit() and len(termo_normalizado) >= 4
                    and len(codigo_norm) >= 2 and codigo_norm.isdigit() and termo_normalizado.startswith(codigo_norm)):
                return True
        return any(termo_lower in str(col).lower() for col in linha)

    def analisar_match(cls, termo, termo_normalizado=None):
        """Retorna (encontrou, idx_aba_visivel, match_exato).
        Índices das abas visíveis (NBS oculto):
        0 = NCM | 1 = Exceção | 2 = Redução aplicada | 3 = Base legal
        """
        if not termo:
            return True, 0, False
        termo = termo.lower()

        if termo_normalizado is None:
            termo_normalizado = normalizar_ncm(termo)

        eh_busca_ncm = termo_normalizado.isdigit() and len(termo_normalizado) >= 4

        d = cls.get("detalhes", {})
        mapa_abas = [('ncms', 0), ('excecoes', 1), ('reducoes', 2), ('fundamentacao', 3)]

        for chave, idx in mapa_abas:
            for linha in d.get(chave, []):
                if chave in ['ncms', 'excecoes'] and linha:
                    codigo_normalizado = normalizar_ncm(linha[0])
                    if codigo_normalizado == termo_normalizado:
                        return True, idx, True
                    if termo_normalizado in codigo_normalizado or termo in str(linha[0]).lower():
                        return True, idx, False
                if any(termo in str(col).lower() for col in linha):
                    return True, idx, False

        if eh_busca_ncm:
            tam, _ = cobertura_ncm(cls, termo_normalizado)
            if tam:
                return True, 0, False

        if not eh_busca_ncm:
            if (termo in str(cls.get("codigo", "")).lower() or
                    termo in str(cls.get("descricao", "")).lower() or
                    termo in str(cls.get("aplicacao", "")).lower()):
                return True, 0, False

        return False, 0, False

    def criar_badge_aliquota(cls, ano, cst_codigo=""):
        op_sel = dd_operacao.value or "Todas"
        dest_sel = dd_destinatario.value or "Todos"
        cbs, ibs_est, ibs_mun, total, red = calcular_aliquotas_estimadas(cls, ano, cst_codigo, op_sel, dest_sel)
        eh_zero = total == 0.0
        texto = (
            "Não incidência / Isento (0,00%)"
            if (str(cst_codigo).strip() in CSTS_ZERO_IMPOSTO or op_sel in OPERACOES_NAO_INCIDENCIA)
            else f"CBS {formatar_pct_br(cbs)}  ·  IBS Est. {formatar_pct_br(ibs_est)}  ·  IBS Mun. {formatar_pct_br(ibs_mun)}  ·  Total {formatar_pct_br(total)}"
        )
        return ft.Container(
            content=ft.Text(
                texto,
                size=11,
                weight="bold",
                color="#a5d6a7" if eh_zero else ("#e1bee7" if red > 0 else "#ffd54f"),
            ),
            bgcolor="#1b2e22" if eh_zero else ("#2c2142" if red > 0 else "#2b2316"),
            border=ft.Border.all(1, "#66bb6a" if eh_zero else (COR_LILAS if red > 0 else "#ffb74d")),
            padding=ft.Padding.symmetric(horizontal=8, vertical=3),
            border_radius=6,
        )

    # --- ALERTA DE DESTINAÇÃO (ex.: Anexo IX — insumos agropecuários) ---

    def criar_alerta_destinacao(cls, termo):
        cfg = ALERTAS_DESTINACAO[str(cls.get("codigo", ""))]
        termo_lower = termo.lower().strip()
        termo_norm = normalizar_ncm(termo_lower)
        _, linhas = cobertura_ncm(cls, termo_norm)
        if not linhas:
            linhas = [r for r in cls.get("detalhes", {}).get("ncms", [])
                      if linha_combina_busca('ncms', r, termo_lower, termo_norm)]
        itens, vistos = [], set()
        for r in linhas:
            desc = str(r[1]).strip() if len(r) > 1 else ""
            desc = re.sub(r"^[IVX]+\s*-\s*", "", desc)
            if desc and desc not in vistos:
                vistos.add(desc)
                itens.append((str(r[0]), desc if len(desc) <= 280 else desc[:277] + "..."))
            if len(itens) >= 3:
                break

        corpo = [
            ft.Text(cfg["anexo"], size=12, color="#ffe082", weight="bold"),
            ft.Text(cfg["texto"], size=12, color="#ffe0b2"),
        ]
        for ncm, desc in itens:
            corpo.append(ft.Text(f"Item do anexo — NCM {ncm}: {desc}", size=11, italic=True, color=COR_TEXTO_SEC, selectable=True))

        return ft.Container(
            content=ft.Row([
                ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color="#ffb74d", size=24),
                ft.Column([ft.Text(cfg["titulo"], weight="bold", size=14, color="#ffd54f"), *corpo],
                          spacing=3, expand=True),
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START),
            padding=14,
            bgcolor=COR_AVISO_BG,
            border=ft.Border.all(1, COR_AVISO_BORDA),
            border_radius=10,
            margin=ft.Margin.only(bottom=6),
        )

    def criar_nota_destinacao(cls):
        cfg = ALERTAS_DESTINACAO.get(str(cls.get("codigo", "")))
        if not cfg:
            return None
        return ft.Container(
            content=ft.Row([
                ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=16, color="#ffb74d"),
                ft.Text(cfg["curto"], size=11, color="#ffe0b2", expand=True),
            ], spacing=8),
            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
            bgcolor=COR_AVISO_BG,
            border=ft.Border.all(1, "#5d4323"),
            border_radius=8,
        )

    # --- RESUMO PARA MÚLTIPLOS RESULTADOS ---

    def extrair_resumo_reducao(cls, cst_codigo=""):
        op_sel = dd_operacao.value or "Todas"
        dest_sel = dd_destinatario.value or "Todos"
        if str(cst_codigo).strip() in CSTS_ZERO_IMPOSTO or op_sel in OPERACOES_NAO_INCIDENCIA:
            return "não incidência / 0,00%"
        red = extrair_percentual_reducao(cls)
        if dest_sel == "Órgão Público" and red < REDUTOR_ORGAO_PUBLICO:
            return f"redução de {formatar_pct_br(REDUTOR_ORGAO_PUBLICO)} (Órgão Público)"
        if red > 0:
            return f"redução de {formatar_pct_br(red)}"
        return "alíquota integral"

    def criar_card_multiplos_resultados(termo, lista_matches):
        ano_sel = dd_ano.value or "2027"
        op_sel = dd_operacao.value or "Todas"
        dest_sel = dd_destinatario.value or "Todos"
        itens_resumo = []
        for cst_cod, cls in lista_matches:
            red = extrair_resumo_reducao(cls, cst_cod)
            cbs, ibs_est, ibs_mun, total, _ = calcular_aliquotas_estimadas(cls, ano_sel, cst_cod, op_sel, dest_sel)
            desc = cls.get("descricao", "").strip()
            itens_resumo.append(
                ft.Row([
                    ft.Container(
                        content=ft.Text(f"CST {cst_cod} · {cls.get('codigo', '')}", size=11, weight="bold", color=COR_LILAS),
                        bgcolor="#2a2440",
                        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                        border_radius=5,
                    ),
                    ft.Text(f"{red}", size=12, weight="bold", color="#e1bee7"),
                    ft.Text(
                        f"(CBS {formatar_pct_br(cbs)} / IBS Est. {formatar_pct_br(ibs_est)} / IBS Mun. {formatar_pct_br(ibs_mun)} = {formatar_pct_br(total)})",
                        size=11, color="#a5d6a7", weight="w500"
                    ),
                    ft.Text(f"— {desc}", size=12, color=COR_TEXTO_SEC, expand=True, no_wrap=True, overflow="ellipsis"),
                ], spacing=8)
            )

        titulo_aviso = (
            f"O código '{termo}' aparece em {len(lista_matches)} enquadramentos diferentes — estimativas para {ano_sel}:"
            if termo else
            f"Foram encontrados {len(lista_matches)} enquadramentos para os filtros selecionados (ano {ano_sel}):"
        )

        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Icon(ft.Icons.CALL_SPLIT, color=COR_LILAS, size=20),
                    ft.Text(titulo_aviso, weight="bold", size=13, color=COR_TEXTO, expand=True),
                ], spacing=8),
                ft.Column(itens_resumo, spacing=5),
            ], spacing=8),
            padding=14,
            bgcolor=COR_ALERTA_BG,
            border=ft.Border.all(1, COR_ALERTA_BORDA),
            border_radius=10,
            margin=ft.Margin.only(bottom=6),
        )

    def criar_painel_excecoes_visiveis(excecoes, termo_filtro=""):
        if not excecoes:
            return None

        termo_lower = termo_filtro.lower().strip()
        termo_norm = normalizar_ncm(termo_lower)

        filtradas = []
        if termo_lower:
            for row in excecoes:
                if linha_combina_busca('excecoes', row, termo_lower, termo_norm):
                    filtradas.append(row)
        exibir = filtradas if filtradas else excecoes

        linhas_ui = []
        for row in exibir:
            ncm_apl = str(row[0]) if len(row) > 0 else "-"
            ncm_exc = str(row[1]) if len(row) > 1 else "-"
            linhas_ui.append(
                ft.Row([
                    ft.Icon(ft.Icons.SUBDIRECTORY_ARROW_RIGHT, size=14, color="#ffb74d"),
                    ft.Text("Aplicado:", size=11, weight="bold", color=COR_TEXTO_SEC),
                    ft.Text(ncm_apl, size=12, color=COR_TEXTO),
                    ft.Text("  |  ", size=12, color=COR_BORDA),
                    ft.Text("Exceção:", size=11, weight="bold", color="#ffb74d"),
                    ft.Text(ncm_exc, size=12, color="#ffe0b2", expand=True),
                ], spacing=6)
            )

        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=16, color="#ffb74d"),
                    ft.Text(f"Exceção cadastrada ({len(exibir)})", size=12, weight="bold", color="#ffb74d"),
                ], spacing=6),
                ft.Column(linhas_ui, spacing=4),
            ], spacing=6),
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            bgcolor=COR_AVISO_BG,
            border=ft.Border.all(1, "#5d4323"),
            border_radius=8,
            margin=ft.Margin.only(top=8),
        )

    # --- ATUALIZAÇÃO DE TELA (IBS/CBS) ---

    def mostrar_aviso(mensagem, cor=COR_LILAS_ESCURO):
        page.show_dialog(ft.SnackBar(content=ft.Text(mensagem, color="white"), bgcolor=cor))

    def salvar_db():
        if MODO_SERVIDOR:
            if salvar_dados_json(dados_globais):
                mostrar_aviso("Banco de dados salvo no servidor!", "#2e7d32")
            else:
                mostrar_aviso("Erro ao salvar banco de dados!", "#c62828")
        else:
            mostrar_aviso("Alteração aplicada nesta sessão. Use \"Backup\" para baixar o JSON.")

    # --- ARQUIVOS NA WEB (upload / download pelo navegador) ---

    file_picker = ft.FilePicker()
    if file_picker not in page.services:
        page.services.append(file_picker)

    async def _resolver(valor):
        return await valor if inspect.isawaitable(valor) else valor

    def limpar_downloads_antigos(max_idade=600):
        try:
            agora = time.time()
            for nome in os.listdir(DOWNLOAD_DIR):
                p = os.path.join(DOWNLOAD_DIR, nome)
                if agora - os.path.getmtime(p) > max_idade:
                    shutil.rmtree(p, ignore_errors=True)
        except FileNotFoundError:
            pass
        except Exception:
            traceback.print_exc()

    async def baixar_arquivo(nome, conteudo):
        """Baixa um arquivo no navegador do usuário (save_file com bytes; se falhar, link temporário)."""
        try:
            await file_picker.save_file(dialog_title="Salvar arquivo", file_name=nome, src_bytes=conteudo)
            return
        except Exception:
            traceback.print_exc()

        limpar_downloads_antigos()
        token = uuid.uuid4().hex[:10]
        pasta = os.path.join(DOWNLOAD_DIR, token)
        os.makedirs(pasta, exist_ok=True)
        with open(os.path.join(pasta, nome), "wb") as fh:
            fh.write(conteudo)

        dlg_dl = ft.AlertDialog(
            title=ft.Text("Arquivo pronto", color=COR_TEXTO, weight="bold"),
            bgcolor=COR_SUPERFICIE,
            content=ft.Text(nome, color=COR_TEXTO_SEC),
            actions=[
                ft.TextButton("Fechar", on_click=lambda e: fechar_dialogo(dlg_dl)),
                ft.ElevatedButton("Baixar", icon=ft.Icons.DOWNLOAD_OUTLINED, style=style_lilas,
                                  url=f"/downloads/{token}/{nome}",
                                  on_click=lambda e: fechar_dialogo(dlg_dl)),
            ],
        )
        abrir_dialogo(dlg_dl)

    async def _aguardar_upload(caminho, timeout=90):
        """Espera o arquivo enviado pelo navegador aparecer (e parar de crescer) em uploads/."""
        limite = time.time() + timeout
        tamanho_anterior = -1
        while time.time() < limite:
            if os.path.exists(caminho):
                tamanho = os.path.getsize(caminho)
                if tamanho > 0 and tamanho == tamanho_anterior:
                    return True
                tamanho_anterior = tamanho
            await asyncio.sleep(0.5)
        return False

    def _ler_backup_json(caminho):
        with open(caminho, "r", encoding="utf-8") as fh:
            dados = json.load(fh)
        if not isinstance(dados, list) or any(not isinstance(x, dict) or "codigo" not in x for x in dados):
            raise ValueError("JSON fora do formato esperado")
        return dados

    async def importar_arquivo(e):
        """Importa o HTML do portal (mescla na base) ou restaura um backup JSON (substitui a base)."""
        if not EDITAVEL:
            return
        try:
            arquivos = await file_picker.pick_files(
                dialog_title="Importar HTML do portal ou backup JSON",
                allowed_extensions=["html", "htm", "json"],
                allow_multiple=False,
            )
        except Exception:
            traceback.print_exc()
            mostrar_aviso("Importação indisponível nesta versão do Flet (use flet>=1.0).", "#c62828")
            return
        if not arquivos:
            return

        f = arquivos[0]
        pasta_sessao = uuid.uuid4().hex
        nome_seguro = re.sub(r"[^\w.\-]", "_", f.name) or "arquivo"
        destino = os.path.join(UPLOAD_DIR, pasta_sessao, nome_seguro)
        mostrar_aviso(f"Enviando {f.name}...")
        try:
            url = await _resolver(page.get_upload_url(f"{pasta_sessao}/{nome_seguro}", 600))
            await file_picker.upload([ft.FilePickerUploadFile(id=f.id, name=f.name, upload_url=url)])
            if not await _aguardar_upload(destino):
                mostrar_aviso("Tempo esgotado ao enviar o arquivo.", "#c62828")
                return

            if nome_seguro.lower().endswith(".json"):
                novos = await asyncio.to_thread(_ler_backup_json, destino)
                for cst in novos:
                    if not cst.get("inicio") or cst.get("inicio") == "01/01/2025":
                        cst["inicio"] = "01/01/2027"
                dados_globais[:] = novos
                estado_expansao['csts'].clear()
                estado_expansao['classificacoes'].clear()
                salvar_db()
                atualizar_busca(txt_busca.value)
                mostrar_aviso(f"Backup restaurado: {len(novos)} CST(s).", "#2e7d32")
            else:
                novos = await asyncio.to_thread(processar_html, destino)
                if not novos:
                    mostrar_aviso("Nenhuma tabela de CST/Classificação reconhecida no HTML.", "#ef6c00")
                    return
                qtd = mesclar_dados(dados_globais, novos)
                salvar_db()
                atualizar_busca(txt_busca.value)
                mostrar_aviso(f"Importação concluída: {len(novos)} CST(s) lidos, {qtd} novo(s) item(ns).", "#2e7d32")
        except Exception:
            traceback.print_exc()
            mostrar_aviso("Não foi possível importar o arquivo.", "#c62828")
        finally:
            shutil.rmtree(os.path.join(UPLOAD_DIR, pasta_sessao), ignore_errors=True)

    async def exportar_excel(e):
        if not dados_globais:
            mostrar_aviso("Não há dados para exportar.", "#ef6c00")
            return
        conteudo = await asyncio.to_thread(gerar_excel_bytes, dados_globais)
        if not conteudo:
            mostrar_aviso("Erro ao gerar o Excel!", "#c62828")
            return
        await baixar_arquivo("Relatorio_Lucas_Souza.xlsx", conteudo)

    async def salvar_click(e):
        if not EDITAVEL:
            return
        if MODO_SERVIDOR:
            salvar_db()
        else:
            await baixar_arquivo("backup_lucas_souza.json", dados_para_bytes(dados_globais))

    def atualizar_label_ano():
        ano_sel = dd_ano.value or "2027"
        info = ALIQUOTAS_POR_ANO.get(ano_sel, ALIQUOTAS_POR_ANO["2027"])
        lbl_resumo_ano.value = (
            f"Referência {ano_sel}: CBS {formatar_pct_br(info['cbs'])} | "
            f"IBS Est. {formatar_pct_br(info['ibs_est'])} | "
            f"IBS Mun. {formatar_pct_br(info['ibs_mun'])} — {info['obs']}"
        )

    def atualizar_interface():
        novos_controles = []
        termo = txt_busca.value.strip()
        ano_sel = dd_ano.value or "2027"
        op_sel = dd_operacao.value or "Todas"
        dest_sel = dd_destinatario.value or "Todos"
        atualizar_label_ano()

        # Regra automática para operações sem incidência (independente do NCM)
        if op_sel in OPERACOES_NAO_INCIDENCIA:
            novos_controles.append(
                ft.Container(
                    content=ft.Row([
                        ft.Icon(ft.Icons.VERIFIED_OUTLINED, color="#66bb6a", size=22),
                        ft.Column([
                            ft.Text(
                                f"Operação '{op_sel}' — Regra de Não Incidência / Imunidade (CST 410)",
                                weight="bold", size=13, color="#a5d6a7"
                            ),
                            ft.Text(
                                "CBS: 0,00%  ·  IBS Est.: 0,00%  ·  IBS Mun.: 0,00%  ·  Total: 0,00% — Não há destaque de imposto independente do NCM.",
                                size=12, color=COR_TEXTO_SEC
                            ),
                        ], spacing=2, expand=True)
                    ], spacing=10),
                    padding=14,
                    bgcolor="#16261c",
                    border=ft.Border.all(1, "#66bb6a"),
                    border_radius=10,
                    margin=ft.Margin.only(bottom=6),
                )
            )
        elif dest_sel == "Órgão Público":
            base = ALIQUOTAS_POR_ANO.get(ano_sel, ALIQUOTAS_POR_ANO["2027"])
            fator_op = 1.0 - (REDUTOR_ORGAO_PUBLICO / 100.0)
            cbs_op = base["cbs"] * fator_op
            ibs_est_op = base["ibs_est"] * fator_op
            ibs_mun_op = base["ibs_mun"] * fator_op
            total_op = cbs_op + ibs_est_op + ibs_mun_op
            novos_controles.append(
                ft.Container(
                    content=ft.Row([
                        ft.Icon(ft.Icons.ACCOUNT_BALANCE, color=COR_LILAS, size=22),
                        ft.Column([
                            ft.Text(
                                f"Destinatário 'Órgão Público' ({op_sel}) — Redutor de {formatar_pct_br(REDUTOR_ORGAO_PUBLICO)} (LC 214/2025)",
                                weight="bold", size=13, color=COR_LILAS_SUAVE
                            ),
                            ft.Text(
                                f"Alíquota estimada ({ano_sel}) aplicando {formatar_pct_br(REDUTOR_ORGAO_PUBLICO)}: "
                                f"CBS {formatar_pct_br(cbs_op)} · IBS Est. {formatar_pct_br(ibs_est_op)} · "
                                f"IBS Mun. {formatar_pct_br(ibs_mun_op)} · Total {formatar_pct_br(total_op)} "
                                f"(prevalece redução maior caso o produto possua).",
                                size=12, color=COR_TEXTO_SEC
                            ),
                        ], spacing=2, expand=True)
                    ], spacing=10),
                    padding=14,
                    bgcolor=COR_ALERTA_BG,
                    border=ft.Border.all(1, COR_LILAS),
                    border_radius=10,
                    margin=ft.Margin.only(bottom=6),
                )
            )

        if modo_tributacao_integral[0]:
            base = ALIQUOTAS_POR_ANO.get(ano_sel, ALIQUOTAS_POR_ANO["2027"])
            total_base = base["cbs"] + base["ibs_est"] + base["ibs_mun"]
            desc_api = descricao_ncm_api[0]
            if desc_api == "NÃO_ENCONTRADO":
                texto_api = "Código NCM não encontrado na tabela oficial (BrasilAPI)."
                cor_api = "#ff8a65"
            elif desc_api:
                texto_api = f"Produto (BrasilAPI): {desc_api}"
                cor_api = "#a5d6a7"
            else:
                texto_api = "Informe os 8 dígitos ou verifique a conexão para consultar a descrição oficial."
                cor_api = COR_TEXTO_SEC

            novos_controles.append(
                ft.Container(
                    content=ft.Row([
                        ft.Icon(ft.Icons.INFO_OUTLINE, color="#ffb74d", size=24),
                        ft.Column([
                            ft.Text(
                                f"NCM '{termo}' sem regra específica — Tributação integral (CST 000 / 000001)",
                                weight="bold", size=14, color="#ffd54f"
                            ),
                            ft.Text(
                                f"Alíquota estimada ({ano_sel}): CBS {formatar_pct_br(base['cbs'])} · "
                                f"IBS Est. {formatar_pct_br(base['ibs_est'])} · "
                                f"IBS Mun. {formatar_pct_br(base['ibs_mun'])} · Total {formatar_pct_br(total_base)}",
                                size=12, color="#ffe082", weight="bold"
                            ),
                            ft.Text(texto_api, size=12, color=cor_api, italic=True),
                        ], spacing=2, expand=True)
                    ], spacing=12),
                    padding=14,
                    bgcolor=COR_AVISO_BG,
                    border=ft.Border.all(1, COR_AVISO_BORDA),
                    border_radius=10,
                    margin=ft.Margin.only(bottom=6)
                )
            )

        if termo.strip():
            ja_alertado = set()
            for _cst_cod, _cls in matches_multiplos:
                cod_cls = str(_cls.get("codigo", ""))
                if cod_cls in ALERTAS_DESTINACAO and cod_cls not in ja_alertado:
                    ja_alertado.add(cod_cls)
                    novos_controles.append(criar_alerta_destinacao(_cls, termo))

        if len(matches_multiplos) > 1:
            novos_controles.append(criar_card_multiplos_resultados(termo, matches_multiplos))

        if not dados_view:
            novos_controles.append(
                ft.Container(
                    content=ft.Text("Nenhum resultado encontrado para a busca / filtros selecionados.", color=COR_TEXTO_SEC, size=14),
                    padding=20,
                    alignment=ft.Alignment.CENTER,
                )
            )
        else:
            exibir = dados_view[:80]
            for c in exibir:
                novos_controles.append(criar_pai(c))

            if len(dados_view) > 80:
                novos_controles.append(
                    ft.Text(f"... e mais {len(dados_view) - 80} itens ocultos.", italic=True, color=COR_TEXTO_SEC, size=12)
                )

        lista_csts.controls = novos_controles
        page.update()

    def atualizar_busca(termo=None):
        try:
            if termo is None:
                termo = txt_busca.value

            op_sel = dd_operacao.value or "Todas"
            dest_sel = dd_destinatario.value or "Todos"
            tem_filtro_lc = (op_sel != "Todas") or (dest_sel != "Todos")

            resultados = []
            modo_tributacao_integral[0] = False
            descricao_ncm_api[0] = None
            matches_multiplos.clear()
            termo_lower = termo.lower().strip()

            if not termo_lower and not tem_filtro_lc:
                resultados = list(dados_globais)
            else:
                termo_normalizado = normalizar_ncm(termo_lower)
                eh_busca_ncm = termo_normalizado.isdigit() and len(termo_normalizado) >= 4

                matches_exatos = []
                matches_parciais = []
                matches_exatos_info = []
                matches_parciais_info = []

                for cst in dados_globais:
                    match_pai = bool(termo_lower) and (
                        termo_lower in str(cst.get("codigo", "")).lower() or
                        termo_lower in str(cst.get("descricao", "")).lower()
                    )

                    if match_pai and not eh_busca_ncm and not tem_filtro_lc:
                        matches_parciais.append(cst)
                        continue

                    tem_match_exato = False
                    tem_match_parcial = False

                    for cls in cst.get("classificacoes", []):
                        if not combina_filtros_lc(cst, cls, op_sel, dest_sel):
                            continue

                        if not termo_lower:
                            tem_match_parcial = True
                            matches_parciais_info.append((cst.get("codigo", ""), cls))
                            continue

                        m, idx, exato = analisar_match(cls, termo_lower, termo_normalizado)
                        if m:
                            if exato:
                                tem_match_exato = True
                                matches_exatos_info.append((cst.get("codigo", ""), cls))
                            else:
                                tem_match_parcial = True
                                matches_parciais_info.append((cst.get("codigo", ""), cls))

                    if tem_match_exato:
                        matches_exatos.append(cst)
                    elif tem_match_parcial:
                        matches_parciais.append(cst)

                if eh_busca_ncm and matches_exatos:
                    resultados = matches_exatos
                    matches_multiplos.extend(matches_exatos_info)
                else:
                    resultados = matches_exatos + matches_parciais
                    matches_multiplos.extend(matches_exatos_info + matches_parciais_info)

                # Fallback para CST 000 + BrasilAPI
                if eh_busca_ncm and not resultados and not tem_filtro_lc:
                    cst_integral = next((c for c in dados_globais if str(c.get("codigo")) == "000"), None)
                    if cst_integral:
                        resultados = [cst_integral]
                    modo_tributacao_integral[0] = True
                    if len(termo_normalizado) == 8:
                        descricao_ncm_api[0] = consultar_ncm_brasilapi(termo_normalizado, somente_cache=True)
                    else:
                        descricao_ncm_api[0] = None

            dados_view[:] = resultados
            atualizar_interface()

        except Exception as erro:
            print("ERRO CRÍTICO NA BUSCA:")
            traceback.print_exc()
            lista_csts.controls = [ft.Container(
                content=ft.Text(f"Erro ao montar a lista: {type(erro).__name__}: {erro}", color="#ef9a9a", size=13, selectable=True),
                padding=16, bgcolor=COR_ALERTA_BG, border=ft.Border.all(1, "#ef5350"), border_radius=10)]
            page.update()

    # --- EVENTOS DE BUSCA E FILTROS ---

    async def buscar_com_api(termo):
        """Aquece o cache da BrasilAPI fora do loop (rede) e só então atualiza a tela."""
        n = normalizar_ncm(str(termo).lower().strip())
        if n.isdigit() and len(n) == 8:
            await asyncio.to_thread(consultar_ncm_brasilapi, n)
        atualizar_busca(termo)

    async def filtrar_on_change(e):
        busca_versao[0] += 1
        minha = busca_versao[0]
        await asyncio.sleep(0.45)          # debounce: só busca quando parar de digitar
        if minha != busca_versao[0]:
            return
        await buscar_com_api(txt_busca.value)

    async def ao_mudar_filtro(e):
        await buscar_com_api(txt_busca.value)

    def limpar_filtros(e):
        txt_busca.value = ""
        dd_ano.value = "2027"
        dd_operacao.value = "Todas"
        dd_destinatario.value = "Todos"
        atualizar_busca("")

    # --- INTERFACE E COMPONENTES ---

    def abrir_dialogo(dialog):
        page.show_dialog(dialog)

    def fechar_dialogo(dialog):
        page.pop_dialog()

    def abrir_editor(titulo, campos_vals, on_save):
        if not EDITAVEL:
            return
        inputs = [ft.TextField(label=k, value=str(v), width=450, border_color=COR_BORDA, focused_border_color=COR_LILAS)
                  for k, v in campos_vals.items()]

        def salvar_click(e):
            vals = [i.value for i in inputs]
            on_save(vals)
            fechar_dialogo(dlg)
            atualizar_busca(txt_busca.value)

        dlg = ft.AlertDialog(
            title=ft.Text(titulo, color=COR_TEXTO, weight="bold"),
            bgcolor=COR_SUPERFICIE,
            content=ft.Column(inputs, height=280, scroll=ft.ScrollMode.AUTO, spacing=10),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda e: fechar_dialogo(dlg)),
                ft.ElevatedButton("Confirmar", on_click=salvar_click, style=style_lilas)
            ]
        )
        abrir_dialogo(dlg)

    def criar_tabela_crud(chave, colunas, dados_lista, termo_filtro=""):
        if not dados_lista:
            return ft.Text("Sem registros.", color=COR_TEXTO_SEC, italic=True, size=12)

        termo_lower = termo_filtro.lower().strip()
        termo_norm = normalizar_ncm(termo_lower)
        filtrar_linhas = bool(termo_lower) and chave in ['ncms', 'nbs', 'excecoes']

        itens_exibir = []
        for idx_real, row in enumerate(dados_lista):
            if not filtrar_linhas or linha_combina_busca(chave, row, termo_lower, termo_norm):
                itens_exibir.append((idx_real, row))

        if filtrar_linhas and not itens_exibir:
            itens_exibir = list(enumerate(dados_lista))

        def edit(idx_real):
            row = dados_lista[idx_real]
            vals = {col: (row[idx] if idx < len(row) else "") for idx, col in enumerate(colunas)}

            def salvar_edicao(n):
                dados_lista[idx_real] = n
                salvar_db()
                atualizar_busca(txt_busca.value)

            abrir_editor("Editar Registro", vals, salvar_edicao)

        def delete(idx_real):
            if not EDITAVEL:
                return
            dados_lista.pop(idx_real)
            salvar_db()
            atualizar_busca(txt_busca.value)

        rows = []
        for idx_real, row in itens_exibir:
            cells = [ft.DataCell(ft.Text(str(x)[:70], size=12, color=COR_TEXTO)) for x in row[:len(colunas)]]
            while len(cells) < len(colunas):
                cells.append(ft.DataCell(ft.Text("")))
            if EDITAVEL:
                cells.append(ft.DataCell(ft.Row([
                    ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_color=COR_LILAS, icon_size=16,
                                  on_click=lambda e, x=idx_real: edit(x)),
                    ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_color="#ef5350", icon_size=16,
                                  on_click=lambda e, x=idx_real: delete(x))
                ], spacing=0)))
            rows.append(ft.DataRow(cells=cells))

        return ft.DataTable(
            columns=[ft.DataColumn(ft.Text(c, weight="bold", color=COR_LILAS, size=12)) for c in colunas] + (
                [ft.DataColumn(ft.Text("", size=12))] if EDITAVEL else []),
            rows=rows,
            border=ft.Border.all(1, COR_BORDA),
            border_radius=8,
            heading_row_color=COR_SUPERFICIE,
            heading_row_height=36,
            data_row_min_height=36,
            column_spacing=20,
        )

    def criar_conteudo_aba(chave, cols, d, termo_filtro=""):
        if chave not in d:
            d[chave] = []
        lst = d[chave]

        def add(e):
            def salvar_novo(vals):
                lst.append(vals)
                salvar_db()
                atualizar_busca(txt_busca.value)

            abrir_editor(f"Adicionar em {chave.upper()}", {c: "" for c in cols}, salvar_novo)

        controles = []
        if EDITAVEL:
            controles.append(ft.Row([
                ft.TextButton("+ Adicionar", icon=ft.Icons.ADD, on_click=add,
                              style=ft.ButtonStyle(color=COR_LILAS_SUAVE))
            ], alignment="end"))
        controles.append(ft.Column([criar_tabela_crud(chave, cols, lst, termo_filtro)], scroll=ft.ScrollMode.AUTO))

        if chave != "excecoes" and d.get("excecoes"):
            painel_exc = criar_painel_excecoes_visiveis(d.get("excecoes", []), termo_filtro)
            if painel_exc:
                controles.append(painel_exc)

        return ft.Column(controles, spacing=4)

    def criar_filho(cls, tab_idx=0, expandir=False, termo_filtro="", cst_codigo=""):
        d = cls.get("detalhes", {})
        ano_sel = dd_ano.value or "2027"
        abas = [
            ("NCM", ["NCM", "Anexo", "Início", "Fim"], "ncms"),
            ("Exceção", ["NCM Apl", "NCM Exc", "Início", "Fim"], "excecoes"),
            ("Redução aplicada", ["Imp", "% Red", "Início", "Fim"], "reducoes"),
            ("Base legal", ["Resumo", "Texto", "Ref", "Início", "Fim"], "fundamentacao"),
        ]

        aba_ativa = [tab_idx if 0 <= tab_idx < len(abas) else 0]
        conteudo_aba = ft.Container(
            content=criar_conteudo_aba(abas[aba_ativa[0]][2], abas[aba_ativa[0]][1], d, termo_filtro),
            padding=ft.Padding.only(top=6),
        )
        botoes_abas = []

        def selecionar_aba(idx):
            aba_ativa[0] = idx
            conteudo_aba.content = criar_conteudo_aba(abas[idx][2], abas[idx][1], d, termo_filtro)
            for i, b in enumerate(botoes_abas):
                b.bgcolor = COR_LILAS_ESCURO if i == idx else COR_SUPERFICIE
                b.border = ft.Border.all(1, COR_LILAS if i == idx else COR_BORDA)
            page.update()

        for i, (n, c, k) in enumerate(abas):
            btn_aba = ft.Container(
                content=ft.Text(f"{n} ({len(d.get(k, []))})", size=11, weight="bold", color=COR_TEXTO),
                padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                bgcolor=COR_LILAS_ESCURO if i == aba_ativa[0] else COR_SUPERFICIE,
                border=ft.Border.all(1, COR_LILAS if i == aba_ativa[0] else COR_BORDA),
                border_radius=16,
                ink=True,
                on_click=lambda e, idx=i: selecionar_aba(idx),
            )
            botoes_abas.append(btn_aba)

        def save_head(v):
            cls["codigo"], cls["descricao"], cls["aplicacao"] = v[0], v[1], v[2]
            salvar_db()
            atualizar_busca(txt_busca.value)

        def deletar_classificacao(e):
            if not EDITAVEL:
                return
            def confirmar_exclusao(e):
                for cst in dados_globais:
                    if cls in cst.get("classificacoes", []):
                        cst["classificacoes"].remove(cls)
                        break
                estado_expansao['classificacoes'].discard(cls.get("codigo", ""))
                salvar_db()
                fechar_dialogo(dlg_confirm)
                atualizar_busca(txt_busca.value)

            dlg_confirm = ft.AlertDialog(
                title=ft.Text("Confirmar Exclusão"),
                bgcolor=COR_SUPERFICIE,
                content=ft.Text(f"Deseja excluir a classificação {cls.get('codigo', '')}?"),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda e: fechar_dialogo(dlg_confirm)),
                    ft.ElevatedButton("Excluir", on_click=confirmar_exclusao, bgcolor="#c62828", color="white")
                ]
            )
            abrir_dialogo(dlg_confirm)

        cls_codigo = cls.get("codigo", "")
        deve_expandir = expandir or (cls_codigo in estado_expansao['classificacoes'])

        def on_change_expansao(e):
            if _expandido(e):
                estado_expansao['classificacoes'].add(cls_codigo)
            else:
                estado_expansao['classificacoes'].discard(cls_codigo)

        header = ft.Row([
            ft.Container(
                content=ft.Text(cls["codigo"], weight="bold", color=COR_LILAS, size=12),
                bgcolor="#28223d",
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                border_radius=6,
            ),
            ft.Text(cls.get("descricao", ""), size=13, color=COR_TEXTO, no_wrap=True, overflow="ellipsis", expand=True),
            criar_badge_aliquota(cls, ano_sel, cst_codigo),
            *([
                ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_size=15, icon_color=COR_TEXTO_SEC,
                              on_click=lambda e: abrir_editor("Editar Classificação",
                                                              {"Código": cls["codigo"],
                                                               "Descrição": cls.get("descricao", ""),
                                                               "Aplicação": cls.get("aplicacao", "")},
                                                              save_head)),
                ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_size=15, icon_color="#ef5350",
                              on_click=deletar_classificacao),
            ] if EDITAVEL else [])
        ], spacing=8)

        nota_dest = criar_nota_destinacao(cls)

        tile = ft.ExpansionTile(
            title=header,
            controls=[
                ft.Container(
                    content=ft.Column([
                        *([nota_dest] if nota_dest else []),
                        ft.Row(botoes_abas, spacing=6, scroll=ft.ScrollMode.AUTO),
                        conteudo_aba,
                    ], spacing=6),
                    padding=12,
                    bgcolor=COR_FUNDO,
                    border_radius=8,
                    margin=ft.Margin.only(left=8, right=8, bottom=8),
                )
            ],
            bgcolor=COR_CARD,
            collapsed_bgcolor=COR_CARD,
            text_color=COR_TEXTO,
            icon_color=COR_LILAS,
            collapsed_icon_color=COR_TEXTO_SEC,
            shape=ft.RoundedRectangleBorder(radius=8),
            collapsed_shape=ft.RoundedRectangleBorder(radius=8),
            expanded=deve_expandir,
            on_change=on_change_expansao
        )
        return tile

    def criar_pai(cst):
        termo = txt_busca.value.strip()
        op_sel = dd_operacao.value or "Todas"
        dest_sel = dd_destinatario.value or "Todos"
        tem_filtro_lc = (op_sel != "Todas") or (dest_sel != "Todos")
        cst_codigo = cst.get("codigo", "")

        vigencia_exibir = str(cst.get('inicio', '')).strip()
        if not vigencia_exibir or vigencia_exibir == "01/01/2025":
            vigencia_exibir = "01/01/2027"

        match_pai = termo and (termo.lower() in str(cst["codigo"]).lower() or termo.lower() in str(
            cst.get("descricao", "")).lower())

        eh_fallback_integral = modo_tributacao_integral[0] and str(cst.get("codigo")) == "000"

        children = []
        algum_expandido = False

        for c in cst["classificacoes"]:
            if not combina_filtros_lc(cst, c, op_sel, dest_sel) and not eh_fallback_integral:
                continue

            m, idx, exato = analisar_match(c, termo)
            if eh_fallback_integral and str(c.get("codigo")) == "000001":
                children.append(criar_filho(c, 0, True, termo, cst_codigo))
                algum_expandido = True
            elif not termo and not tem_filtro_lc:
                children.append(criar_filho(c, 0, False, "", cst_codigo))
            elif match_pai and not tem_filtro_lc:
                children.append(criar_filho(c, 0, False, "", cst_codigo))
            elif m:
                children.append(criar_filho(c, idx, True, termo, cst_codigo))
                algum_expandido = True

        def save_pai(v):
            cst["codigo"], cst["descricao"] = v[0], v[1]
            if len(v) > 2:
                cst["inicio"] = v[2]
            salvar_db()
            atualizar_busca(txt_busca.value)

        def deletar_cst(e):
            if not EDITAVEL:
                return
            def confirmar_exclusao(e):
                dados_globais.remove(cst)
                estado_expansao['csts'].discard(cst_codigo)
                for cls in cst.get("classificacoes", []):
                    estado_expansao['classificacoes'].discard(cls.get("codigo", ""))
                salvar_db()
                fechar_dialogo(dlg_confirm)
                atualizar_busca(txt_busca.value)

            dlg_confirm = ft.AlertDialog(
                title=ft.Text("Confirmar Exclusão"),
                bgcolor=COR_SUPERFICIE,
                content=ft.Text(f"Deseja excluir o CST {cst_codigo} e todas as suas classificações?"),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda e: fechar_dialogo(dlg_confirm)),
                    ft.ElevatedButton("Excluir", on_click=confirmar_exclusao, bgcolor="#c62828", color="white")
                ]
            )
            abrir_dialogo(dlg_confirm)

        deve_expandir = match_pai or algum_expandido or eh_fallback_integral or (cst_codigo in estado_expansao['csts'])

        def on_change_expansao_cst(e):
            if _expandido(e):
                estado_expansao['csts'].add(cst_codigo)
            else:
                estado_expansao['csts'].discard(cst_codigo)

        tile = ft.ExpansionTile(
            leading=ft.Icon(ft.Icons.FOLDER_OUTLINED, color=COR_LILAS, size=22),
            title=ft.Row([
                ft.Text(cst["codigo"], weight="bold", size=15, color=COR_LILAS, width=48),
                ft.Text(cst.get("descricao", ""), size=15, weight="w500", color=COR_TEXTO,
                        no_wrap=True, overflow="ellipsis", expand=True),
                *([
                    ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_color=COR_TEXTO_SEC, icon_size=16,
                                  on_click=lambda e: abrir_editor("Editar CST",
                                                                  {"Código": cst["codigo"],
                                                                   "Descrição": cst.get("descricao", ""),
                                                                   "Vigência": vigencia_exibir},
                                                                  save_pai)),
                    ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_color="#ef5350", icon_size=16,
                                  on_click=deletar_cst),
                ] if EDITAVEL else [])
            ], spacing=8),
            subtitle=ft.Text(f"Vigência: {vigencia_exibir}", size=11, color=COR_TEXTO_SEC),
            controls=[
                ft.Container(
                    ft.Column(children, spacing=6),
                    padding=ft.Padding.only(left=14, right=10, bottom=10, top=4),
                    bgcolor=COR_SUPERFICIE,
                )
            ],
            bgcolor=COR_SUPERFICIE,
            collapsed_bgcolor=COR_SUPERFICIE,
            text_color=COR_TEXTO,
            icon_color=COR_LILAS,
            collapsed_icon_color=COR_TEXTO_SEC,
            expanded=deve_expandir,
            on_change=on_change_expansao_cst
        )
        return ft.Container(
            content=tile,
            border=ft.Border.all(1, COR_BORDA),
            border_radius=12,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        )

    # --- CABEÇALHO E FILTROS (IBS/CBS) ---

    txt_busca = ft.TextField(
        hint_text="Buscar NCM, CST ou descrição...",
        prefix_icon=ft.Icons.SEARCH,
        expand=True,
        height=42,
        text_size=14,
        content_padding=ft.Padding.symmetric(horizontal=16, vertical=8),
        border_radius=24,
        bgcolor=COR_FUNDO,
        border_color=COR_BORDA,
        focused_border_color=COR_LILAS,
        color=COR_TEXTO,
        hint_style=ft.TextStyle(color=COR_TEXTO_SEC),
        on_change=filtrar_on_change,
    )

    dd_ano = ft.Dropdown(
        label="Ano / Vigência",
        value="2027",
        options=[ft.DropdownOption(key=a, text=a) for a in ALIQUOTAS_POR_ANO.keys()],
        width=135,
        text_size=13,
        bgcolor=COR_FUNDO,
        border_color=COR_BORDA,
        focused_border_color=COR_LILAS,
        color=COR_TEXTO,
        border_radius=10,
        content_padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        on_select=ao_mudar_filtro,
    )

    dd_operacao = ft.Dropdown(
        label="Tipo de Operação",
        value="Todas",
        options=[ft.DropdownOption(key=op, text=op) for op in FILTRO_OPERACOES.keys()],
        width=210,
        text_size=13,
        bgcolor=COR_FUNDO,
        border_color=COR_BORDA,
        focused_border_color=COR_LILAS,
        color=COR_TEXTO,
        border_radius=10,
        content_padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        on_select=ao_mudar_filtro,
    )

    dd_destinatario = ft.Dropdown(
        label="Destinatário",
        value="Todos",
        options=[ft.DropdownOption(key=d, text=d) for d in FILTRO_DESTINATARIOS.keys()],
        width=250,
        text_size=13,
        bgcolor=COR_FUNDO,
        border_color=COR_BORDA,
        focused_border_color=COR_LILAS,
        color=COR_TEXTO,
        border_radius=10,
        content_padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        on_select=ao_mudar_filtro,
    )

    btn_limpar = ft.TextButton(
        "Limpar filtros",
        icon=ft.Icons.FILTER_ALT_OFF_OUTLINED,
        on_click=limpar_filtros,
        style=ft.ButtonStyle(color=COR_LILAS_SUAVE),
    )

    # --- ABA ICMS (CST / CSOSN) ---

    txt_busca_icms = ft.TextField(
        hint_text="Buscar CST, CSOSN ou descrição do ICMS (ex.: 60, 500, ST, isenta)...",
        prefix_icon=ft.Icons.SEARCH,
        expand=True,
        height=42,
        text_size=14,
        content_padding=ft.Padding.symmetric(horizontal=16, vertical=8),
        border_radius=24,
        bgcolor=COR_FUNDO,
        border_color=COR_BORDA,
        focused_border_color=COR_LILAS,
        color=COR_TEXTO,
        hint_style=ft.TextStyle(color=COR_TEXTO_SEC),
        visible=False,
        on_change=lambda e: atualizar_busca_icms(),
    )

    dd_regime_icms = ft.Dropdown(
        label="Regime ICMS",
        value="Todos",
        options=[
            ft.DropdownOption(key="Todos", text="Todos"),
            ft.DropdownOption(key="CST (Normal)", text="CST (Normal)"),
            ft.DropdownOption(key="CSOSN (Simples)", text="CSOSN (Simples)"),
        ],
        width=180,
        text_size=13,
        bgcolor=COR_FUNDO,
        border_color=COR_BORDA,
        focused_border_color=COR_LILAS,
        color=COR_TEXTO,
        border_radius=10,
        content_padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        on_select=lambda e: atualizar_busca_icms(),
    )

    def atualizar_busca_icms():
        termo = (txt_busca_icms.value or "").lower().strip()
        regime_sel = dd_regime_icms.value or "Todos"
        cards = []

        for item in BASE_ICMS:
            if regime_sel != "Todos" and item["regime"] != regime_sel:
                continue
            texto_item = f"{item['codigo']} {item['regime']} {item['titulo']} {item['obs']}".lower()
            if termo and termo not in texto_item:
                continue

            eh_simples = "CSOSN" in item["regime"]
            cards.append(
                ft.Container(
                    content=ft.Row([
                        ft.Container(
                            content=ft.Text(item["codigo"], size=14, weight="bold", color=COR_LILAS if not eh_simples else "#a5d6a7"),
                            bgcolor="#28223d" if not eh_simples else "#1b2e22",
                            border=ft.Border.all(1, COR_LILAS if not eh_simples else "#66bb6a"),
                            padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                            border_radius=8,
                            width=64,
                            alignment=ft.Alignment.CENTER,
                        ),
                        ft.Column([
                            ft.Row([
                                ft.Text(item["titulo"], size=14, weight="bold", color=COR_TEXTO),
                                ft.Container(
                                    content=ft.Text(item["regime"], size=10, weight="bold", color=COR_TEXTO_SEC),
                                    bgcolor=COR_FUNDO,
                                    padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                    border_radius=4,
                                ),
                            ], spacing=8),
                            ft.Text(item["obs"], size=12, color=COR_TEXTO_SEC),
                        ], spacing=3, expand=True),
                    ], spacing=12, vertical_alignment="center"),
                    padding=14,
                    bgcolor=COR_SUPERFICIE,
                    border=ft.Border.all(1, COR_BORDA),
                    border_radius=10,
                )
            )

        if not cards:
            cards.append(
                ft.Container(
                    content=ft.Text("Nenhuma situação tributária do ICMS encontrada.", color=COR_TEXTO_SEC, size=14),
                    padding=20,
                    alignment=ft.Alignment.CENTER,
                )
            )

        lista_icms.controls = cards
        page.update()

    painel_filtros_ibs = ft.Row([
        ft.Icon(ft.Icons.FILTER_LIST, size=18, color=COR_LILAS),
        dd_ano,
        dd_operacao,
        dd_destinatario,
        btn_limpar,
        ft.Container(expand=True),
        lbl_resumo_ano,
    ], spacing=10, vertical_alignment="center")

    painel_filtros_icms = ft.Row([
        ft.Icon(ft.Icons.FILTER_LIST, size=18, color=COR_LILAS),
        dd_regime_icms,
        ft.TextButton(
            "Limpar busca ICMS",
            icon=ft.Icons.FILTER_ALT_OFF_OUTLINED,
            on_click=lambda e: (setattr(txt_busca_icms, "value", ""), setattr(dd_regime_icms, "value", "Todos"), atualizar_busca_icms()),
            style=ft.ButtonStyle(color=COR_LILAS_SUAVE),
        ),
        ft.Container(expand=True),
        ft.Text("Referência: CST (Regime Normal) e CSOSN (Simples Nacional)", size=11, color=COR_LILAS_SUAVE, italic=True),
    ], spacing=10, vertical_alignment="center", visible=False)

    aba_principal = ["ibs"]

    def trocar_aba_principal(nova_aba):
        aba_principal[0] = nova_aba
        eh_ibs = (nova_aba == "ibs")
        txt_busca.visible = eh_ibs
        painel_filtros_ibs.visible = eh_ibs
        lista_csts.visible = eh_ibs

        txt_busca_icms.visible = not eh_ibs
        painel_filtros_icms.visible = not eh_ibs
        lista_icms.visible = not eh_ibs

        btn_tab_ibs.bgcolor = COR_LILAS_ESCURO if eh_ibs else COR_CARD
        btn_tab_ibs.border = ft.Border.all(1, COR_LILAS if eh_ibs else COR_BORDA)
        btn_tab_icms.bgcolor = COR_LILAS_ESCURO if not eh_ibs else COR_CARD
        btn_tab_icms.border = ft.Border.all(1, COR_LILAS if not eh_ibs else COR_BORDA)

        if not eh_ibs:
            atualizar_busca_icms()
        page.update()

    btn_tab_ibs = ft.Container(
        content=ft.Text("IBS / CBS (LC 214/2025)", size=12, weight="bold", color=COR_TEXTO),
        padding=ft.Padding.symmetric(horizontal=14, vertical=6),
        bgcolor=COR_LILAS_ESCURO,
        border=ft.Border.all(1, COR_LILAS),
        border_radius=16,
        ink=True,
        on_click=lambda e: trocar_aba_principal("ibs"),
    )
    btn_tab_icms = ft.Container(
        content=ft.Text("ICMS (CST / CSOSN)", size=12, weight="bold", color=COR_TEXTO),
        padding=ft.Padding.symmetric(horizontal=14, vertical=6),
        bgcolor=COR_CARD,
        border=ft.Border.all(1, COR_BORDA),
        border_radius=16,
        ink=True,
        on_click=lambda e: trocar_aba_principal("icms"),
    )

    def criar_novo_cst(e):
        if not EDITAVEL:
            return
        def salvar_novo_cst(vals):
            novo_cst = {
                "codigo": vals[0],
                "descricao": vals[1],
                "inicio": vals[2] if len(vals) > 2 and vals[2] else "01/01/2027",
                "classificacoes": []
            }
            dados_globais.append(novo_cst)
            salvar_db()
            atualizar_busca(txt_busca.value)

        abrir_editor("Novo CST", {"Código": "", "Descrição": "", "Vigência": "01/01/2027"}, salvar_novo_cst)

    def criar_nova_classificacao_em_cst(e):
        if not EDITAVEL:
            return
        if not dados_globais:
            mostrar_aviso("Nenhum CST disponível. Crie um CST primeiro.", "#ef6c00")
            return

        opcoes_cst = ft.Dropdown(
            label="Selecione o CST",
            options=[ft.DropdownOption(key=cst["codigo"], text=f'{cst["codigo"]} - {cst.get("descricao", "")[:50]}') for cst in dados_globais],
            width=450,
            border_color=COR_BORDA,
        )

        def criar_classificacao(e):
            if not opcoes_cst.value:
                return
            cst_selecionado = next((c for c in dados_globais if c["codigo"] == opcoes_cst.value), None)
            if not cst_selecionado:
                return

            fechar_dialogo(dlg_selecao)

            def salvar_nova_cls(vals):
                nova_cls = {
                    "codigo": vals[0],
                    "descricao": vals[1],
                    "aplicacao": vals[2] if len(vals) > 2 else "",
                    "detalhes": {"ncms": [], "nbs": [], "reducoes": [], "fundamentacao": [], "excecoes": []}
                }
                cst_selecionado["classificacoes"].append(nova_cls)
                salvar_db()
                atualizar_busca(txt_busca.value)

            abrir_editor("Nova Classificação", {"Código": "", "Descrição": "", "Aplicação": ""}, salvar_nova_cls)

        dlg_selecao = ft.AlertDialog(
            title=ft.Text("Selecionar CST"),
            bgcolor=COR_SUPERFICIE,
            content=ft.Column([opcoes_cst], height=120),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda e: fechar_dialogo(dlg_selecao)),
                ft.ElevatedButton("Continuar", on_click=criar_classificacao, style=style_lilas)
            ]
        )
        abrir_dialogo(dlg_selecao)

    btn_novo_cst = ft.ElevatedButton("+ CST", style=style_sutil, on_click=criar_novo_cst, height=38)
    btn_nova_cls = ft.ElevatedButton("+ Classif.", style=style_sutil, on_click=criar_nova_classificacao_em_cst, height=38)
    btn_imp = ft.IconButton(ft.Icons.UPLOAD_FILE_OUTLINED, tooltip="Importar HTML do portal ou restaurar backup JSON",
                            icon_color=COR_LILAS_SUAVE, on_click=importar_arquivo)
    btn_xls = ft.IconButton(ft.Icons.TABLE_CHART_OUTLINED, tooltip="Exportar Excel",
                            icon_color=COR_LILAS_SUAVE, on_click=exportar_excel)
    btn_sav = ft.ElevatedButton(
        "Salvar" if MODO_SERVIDOR else "Backup",
        icon=ft.Icons.SAVE_OUTLINED if MODO_SERVIDOR else ft.Icons.DOWNLOAD_OUTLINED,
        tooltip="Salvar no servidor" if MODO_SERVIDOR else "Baixar backup (JSON) com as suas alterações",
        style=style_lilas, on_click=salvar_click, height=38)

    # --- MANUAL DE USO ---

    def abrir_manual(e):
        blocos = []
        for titulo, linhas in MANUAL_USO:
            blocos.append(ft.Text(titulo, size=14, weight="bold", color=COR_LILAS))
            for linha in linhas:
                blocos.append(ft.Text(linha, size=13, color=COR_TEXTO, selectable=True))
            blocos.append(ft.Container(height=6))

        dlg_manual = ft.AlertDialog(
            title=ft.Row([
                ft.Icon(ft.Icons.MENU_BOOK_OUTLINED, color=COR_LILAS, size=22),
                ft.Text("Manual de uso", color=COR_TEXTO, weight="bold"),
            ], spacing=8),
            bgcolor=COR_SUPERFICIE,
            content=ft.Column(blocos, scroll=ft.ScrollMode.AUTO, spacing=6, width=640, height=480),
            actions=[ft.ElevatedButton("Fechar", style=style_lilas, on_click=lambda ev: fechar_dialogo(dlg_manual))],
        )
        abrir_dialogo(dlg_manual)

    btn_manual = ft.IconButton(ft.Icons.HELP_OUTLINE, tooltip="Manual de uso",
                               icon_color=COR_LILAS_SUAVE, on_click=abrir_manual)

    # --- CARIMBO (logo + contato) ---

    def linha_contato(icone, texto, url):
        return ft.Container(
            content=ft.Row([
                ft.Icon(icone, size=16, color=COR_LILAS),
                ft.Text(texto, size=13, color=COR_TEXTO),
            ], spacing=8),
            url=url,
            ink=True,
            border_radius=6,
            tooltip="Abrir",
        )

    def criar_carimbo():
        linhas = []
        if CARIMBO.get("email"):
            linhas.append(linha_contato(ft.Icons.MAIL_OUTLINE, CARIMBO["email"], f"mailto:{CARIMBO['email']}"))
        if CARIMBO.get("telefone"):
            wa = re.sub(r"\D", "", CARIMBO.get("whatsapp", ""))
            linhas.append(linha_contato(ft.Icons.PHONE_OUTLINED, CARIMBO["telefone"],
                                        f"https://wa.me/{wa}" if wa else None))
        return ft.Container(
            content=ft.Row([
                criar_logo(64),
                ft.Column([
                    ft.Text("Suporte / Contato", size=13, weight="bold", color=COR_LILAS),
                    *linhas,
                ], spacing=4),
            ], spacing=14, vertical_alignment="center"),
            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            bgcolor=COR_SUPERFICIE,
            border=ft.Border.all(1, COR_BORDA),
            border_radius=12,
        )

    aviso_sessao = ft.Text(
        "As edições valem só para esta sessão — use \"Backup\" para baixar o JSON." if (EDITAVEL and not MODO_SERVIDOR) else "",
        size=11, color=COR_TEXTO_SEC, italic=True,
    )

    rodape = ft.Container(
        content=ft.Row([
            criar_carimbo(),
            ft.Column([
                ft.Text(f"{CARIMBO['nome']} · {CARIMBO['area']}", size=12, weight="bold", color=COR_LILAS_SUAVE),
                aviso_sessao,
            ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        margin=ft.Margin.only(top=8),
    )

    page.add(
        ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Row([
                        criar_logo(36),
                        ft.Text("Lucas Souza", size=19, weight="bold", color=COR_TEXTO),
                    ], spacing=8),
                    ft.Row([btn_tab_ibs, btn_tab_icms], spacing=6),
                    txt_busca,
                    txt_busca_icms,
                    ft.Row(([btn_novo_cst, btn_nova_cls, btn_imp] if EDITAVEL else []) + [btn_manual, btn_xls] + ([btn_sav] if EDITAVEL else []), spacing=6),
                ], spacing=14, vertical_alignment="center"),
                painel_filtros_ibs,
                painel_filtros_icms,
            ], spacing=10),
            padding=ft.Padding.symmetric(horizontal=18, vertical=12),
            bgcolor=COR_SUPERFICIE,
            border=ft.Border.all(1, COR_BORDA),
            border_radius=14,
            margin=ft.Margin.only(bottom=8),
        ),
        lista_csts,
        lista_icms,
        rodape,
    )

    page.update()

    d = carregar_dados_json()
    for cst in d:
        if cst.get("inicio") == "01/01/2025" or not cst.get("inicio"):
            cst["inicio"] = "01/01/2027"
    dados_globais.extend(d)
    atualizar_busca("")


if __name__ == "__main__":
    # Render/hosts definem PORT; localmente usa 8550. Abre como site (não como janela desktop).
    opcoes = dict(
        view=ft.AppView.WEB_BROWSER,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8550")),
        assets_dir=ASSETS_DIR,
        upload_dir=UPLOAD_DIR,
    )
    if hasattr(ft, "run"):
        ft.run(main, **opcoes)
    else:
        ft.app(target=main, **opcoes)
