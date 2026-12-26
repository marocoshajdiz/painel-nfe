import streamlit as st
import xmltodict
import pandas as pd
from google import genai
from google.genai import types
import json
import math
import hashlib
import hmac
import psycopg2
from urllib.parse import urlsplit
import io
import re
import time
import random
from datetime import datetime, date
from zoneinfo import ZoneInfo
import pypdf
from leitor_fiscal import ler_xml, ler_pdf, ler_imagem_ocr

st.set_page_config(page_title="Painel de Custos & DRE Spoleto - Capry", layout="wide")

# ----------------- CONTROLE DE ACESSO COM PERMISSÕES -----------------
import secrets as crypto_secrets

MODULOS_PERMISSOES = {
    "dre": "📊 DRE Spoleto", "graficos": "📈 Dashboard de Gráficos",
    "ajustes": "✍️ Ajustes Manuais da DRE", "financeiro": "💳 Financeiro — Cartões, Pix e Voucher",
    "notas": "📸 Escanear & Alimentar Nota", "lancamentos": "📝 Lançamentos do Mês",
    "regras": "🧠 Regras Inteligentes", "contagem": "📋 Contagem de Estoque",
    "inventario": "📦 Inventário e Produtos",
    "movimentacao": "📦 Movimentação de Produtos",
    "fornecedores": "🏢 Cadastro de Fornecedores",
    "boletos": "💳 Boletos",
    "placar": "📺 Placar da TV",
}

def conectar_usuarios():
    url = st.secrets.get("DATABASE_URL", "")
    if not str(url).startswith(("postgresql://", "postgres://")):
        raise RuntimeError("DATABASE_URL não configurada corretamente.")
    return psycopg2.connect(str(url), connect_timeout=12, sslmode="require")

def preparar_usuarios():
    with conectar_usuarios() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS usuarios_acesso_spoleto (
            id BIGSERIAL PRIMARY KEY, usuario TEXT NOT NULL UNIQUE,
            nome TEXT NOT NULL, senha_hash TEXT NOT NULL,
            administrador BOOLEAN NOT NULL DEFAULT FALSE,
            ativo BOOLEAN NOT NULL DEFAULT TRUE,
            permissoes JSONB NOT NULL DEFAULT '[]'::jsonb,
            criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")

def hash_senha(senha):
    salt = crypto_secrets.token_bytes(16)
    chave = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), salt, 600000)
    return "pbkdf2_sha256$600000$" + salt.hex() + "$" + chave.hex()

def verificar_senha(senha, gravado):
    try:
        algoritmo, rodadas, sal, esperado = gravado.split("$")
        if algoritmo != "pbkdf2_sha256": return False
        atual = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(sal), int(rodadas))
        return hmac.compare_digest(atual, bytes.fromhex(esperado))
    except (ValueError, TypeError):
        return False

def consultar_usuario(usuario):
    with conectar_usuarios() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,usuario,nome,senha_hash,administrador,ativo,permissoes FROM usuarios_acesso_spoleto WHERE usuario=%s", (usuario,))
        return cur.fetchone()

def sessao_valida():
    identidade = st.session_state.get("identidade_spoleto")
    if not identidade: return False
    # Revoga acesso imediatamente quando conta for desativada ou permissões alteradas.
    registro = consultar_usuario(identidade["usuario"]) if not identidade.get("bootstrap") else None
    if identidade.get("bootstrap"):
        return bool(st.session_state.get("autenticado"))
    if not registro or not registro[5]: return False
    st.session_state.identidade_spoleto = {"usuario": registro[1], "nome": registro[2], "admin": bool(registro[4]), "permissoes": registro[6] or []}
    return True

try:
    preparar_usuarios()
except Exception as erro:
    st.error(f"Não foi possível preparar o controle de usuários: {erro}")
    st.stop()

if not st.session_state.get("autenticado") or not sessao_valida():
    st.session_state.autenticado = False
    st.session_state.pop("identidade_spoleto", None)
    st.title("🔐 Acesso ao Painel Spoleto")
    with st.form("form_login_spoleto"):
        usuario = st.text_input("Usuário", autocomplete="username").strip()
        senha = st.text_input("Senha", type="password", autocomplete="current-password")
        entrar = st.form_submit_button("Entrar", type="primary")
    if entrar:
        registro = consultar_usuario(usuario)
        if registro and registro[5] and verificar_senha(senha, registro[3]):
            st.session_state.identidade_spoleto = {"usuario": registro[1], "nome": registro[2], "admin": bool(registro[4]), "permissoes": registro[6] or []}
            st.session_state.autenticado = True
            st.rerun()
        elif (hmac.compare_digest(usuario, str(st.secrets.get("LOGIN_USUARIO", "admin")))
              and bool(st.secrets.get("LOGIN_SENHA", ""))
              and hmac.compare_digest(senha, str(st.secrets.get("LOGIN_SENHA", "")))):
            st.session_state.identidade_spoleto = {"usuario": usuario, "nome": "Administrador Geral", "admin": True, "permissoes": list(MODULOS_PERMISSOES), "bootstrap": True}
            st.session_state.autenticado = True
            st.rerun()
        else:
            st.error("Usuário ou senha incorretos, ou conta desativada.")
    st.stop()

identidade = st.session_state.identidade_spoleto
st.sidebar.markdown(f"**👤 {identidade['nome']}**")
st.sidebar.markdown("""
<div class="capry-brand">
  <div class="capry-logo">S P O L E T O</div>
  <div class="capry-name">C A P R Y</div>
  <div class="capry-subtitle">Painel de Custos &amp; DRE</div>
</div>
<div class="capry-profile">
  <span class="capry-avatar">👤</span>
  <span><strong>Painel Spoleto</strong><small>Acesso autorizado</small></span>
</div>
""", unsafe_allow_html=True)

# Visual do menu lateral — não altera cálculos nem consultas ao Supabase.
st.markdown("""
<style>
:root { --capry-navy:#0b1d39; --capry-blue:#2563eb; }
section[data-testid="stSidebar"] {
  background:linear-gradient(155deg,#102b51 0%,#0b1d39 52%,#07152c 100%) !important;
  min-width:320px !important;
}
section[data-testid="stSidebar"] > div { background:transparent !important; }
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] { padding-top:1.1rem; }
section[data-testid="stSidebar"] p, section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] span, section[data-testid="stSidebar"] small { color:#edf4ff; }
.capry-brand { padding:12px 12px 22px; border-bottom:1px solid #ffffff22; margin-bottom:18px; }
.capry-logo { font-size:23px; letter-spacing:2px; font-weight:800; color:#fff; white-space:nowrap; }
.capry-name { font-size:12px; letter-spacing:6px; color:#a9c8f9; margin-top:3px; }
.capry-subtitle { font-size:13px; color:#d7e6ff; margin-top:12px; }
.capry-profile { display:flex; align-items:center; gap:12px; padding:15px 12px;
 background:#ffffff12; border:1px solid #ffffff15; border-radius:15px; margin:0 3px 23px; }
.capry-avatar { display:flex; align-items:center; justify-content:center; width:43px; height:43px;
 background:#1b4e95; border-radius:13px; font-size:23px; }
.capry-profile strong { display:block; color:#fff; font-size:14px; }
.capry-profile small { display:block; color:#b9cbe5; font-size:12px; margin-top:2px; }
section[data-testid="stSidebar"] [data-testid="stSelectbox"] {
 background:#ffffff12; border:1px solid #ffffff14; padding:13px 11px 15px; border-radius:15px;
 margin-bottom:16px;
}
section[data-testid="stSidebar"] [data-testid="stSelectbox"] label p { font-weight:650; font-size:13px; }
section[data-testid="stSidebar"] [data-testid="stSelectbox"] [data-baseweb="select"] > div {
 background:#f9fbff !important; border-radius:10px !important; }
section[data-testid="stSidebar"] [data-testid="stSelectbox"] [data-baseweb="select"] * { color:#132746 !important; }
section[data-testid="stSidebar"] div[role="radiogroup"] { gap:9px; }
section[data-testid="stSidebar"] div[role="radiogroup"] label {
 background:#ffffff0d; border:1px solid #ffffff12; border-radius:13px;
 padding:12px 11px !important; margin:0 !important; min-height:54px;
 transition:background .15s,border-color .15s; cursor:pointer;
}
section[data-testid="stSidebar"] div[role="radiogroup"] label:hover { background:#ffffff1d; border-color:#6ba5ff80; }
section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked),
section[data-testid="stSidebar"] div[role="radiogroup"] label:has([aria-checked="true"]) {
 background:linear-gradient(105deg,#2563ebaa,#123e80); border:1px solid #60a5fa;
 box-shadow:0 3px 15px #2563eb33;
}
section[data-testid="stSidebar"] div[role="radiogroup"] label > div:first-child { display:none !important; }
section[data-testid="stSidebar"] div[role="radiogroup"] label p { font-size:13px; font-weight:620; line-height:1.45; }
section[data-testid="stSidebar"] [data-testid="stRadio"] > label p {
 color:#9fb5d5 !important; font-size:11px; letter-spacing:1.3px; font-weight:750; text-transform:uppercase;
}
section[data-testid="stSidebar"] div.stButton > button {
 background:#ffffff0d !important; border:1px solid #7598c3 !important;
 color:#fff !important; border-radius:12px !important; width:100%;
 min-height:46px; font-weight:650; }
section[data-testid="stSidebar"] div.stButton > button:hover { background:#2563eb44 !important; }
section[data-testid="stSidebar"] hr { border-color:#ffffff26; }
/* Botões primários em azul, sem afetar tabelas ou operações. */
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {
 background:#2563eb !important; border-color:#2563eb !important; }
</style>
""", unsafe_allow_html=True)

st.markdown("""
<style>
div[data-testid="stCameraInput"] { width: 100% !important; max-width: 900px !important; margin: 0 auto; }
div[data-testid="stCameraInput"] video { width: 100% !important; height: 70vh !important; min-height: 480px !important; border-radius: 14px; object-fit: cover !important; border: 2px solid #2563eb; }
div[data-testid="stCameraInput"] button { padding: 0.75rem 1.5rem !important; font-size: 1.1rem !important; border-radius: 10px !important; }
</style>
""", unsafe_allow_html=True)

# ----------------- CATEGORIAS DE CLASSIFICAÇÃO MAPEADAS NO DRE -----------------
MAPA_7_CATEGORIAS = {
    "Demais Alimentos": {"dre": "Alimentos", "det": "Alimentos"},
    "Pratos da Campanha": {"dre": "Alimentos", "det": "Alimentos"},
    "Descartáveis": {"dre": "Descartáveis", "det": "Descartáveis"},
    "Limpeza": {"dre": "Material_De_Uso_E_Consumo", "det": "Material De Limpeza"},
    "Materiais de Uso e Consumo": {"dre": "Material_De_Uso_E_Consumo", "det": "Outros Materiais De Uso E Consumo"},
    "Utensílios": {"dre": "Material_De_Uso_E_Consumo", "det": "Utensílios"},
    "Bebidas": {"dre": "Bebidas", "det": "Bebidas"},
    "Horte": {"dre": "Alimentos", "det": "Alimentos"},
    "Uniformes": {"dre": "Material_De_Uso_E_Consumo", "det": "Uniformes"},
    "Uniforme": {"dre": "Material_De_Uso_E_Consumo", "det": "Uniformes"},
    "Alimentação Funcionário": {"dre": "Benefícios", "det": "Benefícios"},
}
# Classificações adicionais para notas manuais e notas interpretadas pela IA.
# Não incluir CMV consolidado, totais, receitas nem bonificações: são indicadores
# ou valores calculados, e não despesas de itens de notas fiscais.
CLASSIFICACOES_DESPESAS = {
    "FGTS": ("Pessoal", "FGTS"),
    "Gcom": ("Serviços", "Gcom"),
    "Contador": ("Serviços", "Contador"),
    "Carro da Loja": ("Despesas_Nao_Operacionais", "Carro da Loja"),
    "Fretes": ("CMV", "Fretes"),
    "Aluguel": ("Ocupação", "Aluguel"),
    "Ar condicionado": ("Ocupação", "Ar Condicionado"),
    "Condomínio": ("Ocupação", "Condomínio"),
    "Fundo de Promoção": ("Ocupação", "Fundo De Promoção"),
    "IPTU": ("Ocupação", "Iptu"),
    "Taxas e Outros": ("Ocupação", "Taxas E Outros"),
    "Salário": ("Pessoal", "Salário"),
    "Vale Transporte": ("Pessoal", "Vale Transporte"),
    "Farmácia": ("Pessoal", "Farmácia"),
    "Diárias": ("Pessoal", "Diárias"),
    "Adiantamento": ("Pessoal", "Adiantamento"),
    "Encargos": ("Pessoal", "Encargos"),
    "Férias": ("Pessoal", "Férias"),
    "13 salário": ("Pessoal", "13 Salário"),
    "Provisões": ("Pessoal", "Provisões"),
    "Rescisão": ("Pessoal", "Rescisão"),
    "Outros (pessoal)": ("Pessoal", "Outros (pessoal)"),
    "Água e Esgoto": ("Utilidades", "Água E Esgoto"),
    "Energia Elétrica": ("Utilidades", "Energia Elétrica"),
    "Gás": ("Utilidades", "Gás"),
    "Internet": ("Utilidades", "Internet"),
    "Telefone": ("Utilidades", "Telefone"),
    "Outros (utilidades)": ("Utilidades", "Outros (utilidades)"),
    "Serviços": ("Serviços", "Serviços"),
    "Terceiros": ("Serviços", "Terceiros"),
    "Material de Escritório": ("Material_De_Uso_E_Consumo", "Material De Escritório"),
    "Serviço - Manutenção e Reparos": ("Manutenção", "Serviço - Manutenção E Reparos"),
    "Material - Manutenção e Reparos": ("Manutenção", "Material - Manutenção E Reparos"),
    "Comissão agregadores": ("Delivery", "Comissão Agregadores"),
    "Comissão iFood": ("Delivery", "Comissão iFood"),
    "Mensalidade iFood": ("Delivery", "Mensalidade iFood"),
    "Promoções iFood": ("Delivery", "Promoções iFood"),
    "Custo com entrega (motoqueiros)": ("Delivery", "Custo Com Entrega (Motoqueiros)"),
    "Anúncios/Propagandas": ("Marketing", "Anúncios/Propagandas"),
    "Fundo de Marketing": ("Marketing", "Fundo De Marketing"),
    "Royalties": ("Marketing", "Royalties"),
    "Custo Cartão de Crédito": ("Financeiro", "Custo Cartão De Crédito"),
    "Custo Cartão de Débito": ("Financeiro", "Custo Cartão De Débito"),
    "Taxas Pix": ("Financeiro", "Taxas Pix"),
    "Taxas Voucher": ("Financeiro", "Taxas Voucher"),
    "Mensalidade da Máquina": ("Financeiro", "Mensalidade da Máquina"),
    "Imposto Federal": ("Impostos", "Imposto Federal"),
    "Imposto Estadual": ("Impostos", "Imposto Estadual"),
}
# Novas categorias gerenciais do modelo de DRE enviado pelo usuário.
# A classificação é independente da classificação de estoque/CMV.
CLASSIFICACOES_NAO_OPERACIONAIS = {
    'Despesas de Viagens': ("Despesas_Nao_Operacionais", 'Viagens'),
    'Despesas de Convenção': ("Despesas_Nao_Operacionais", 'Convenção'),
    'Rateio de Escritório Administrativo': ("Despesas_Nao_Operacionais", 'Rateio de Escritório Administrativo'),
    'Pessoal - Supervisor e Nutricionista': ("Despesas_Nao_Operacionais", 'Pessoal - Supervisor e Nutricionista'),
    'Empréstimos Bancário': ("Despesas_Nao_Operacionais", 'Empréstimos Bancário'),
    'Pronampe': ("Despesas_Nao_Operacionais", 'Pronampe'),
    'Juros de Empréstimos': ("Despesas_Nao_Operacionais", 'Juros de Empréstimos'),
    'Empréstimo Folha de Pagamento': ("Despesas_Nao_Operacionais", 'Empréstimo Folha de Pagamento'),
    'Capex': ("Despesas_Nao_Operacionais", 'Capex'),
    'Pro Labore': ("Despesas_Nao_Operacionais", 'Pro Labore'),
}
CLASSIFICACOES_DESPESAS.update(CLASSIFICACOES_NAO_OPERACIONAIS)
LISTA_CATEGORIAS_ESTOQUE = list(MAPA_7_CATEGORIAS.keys())
for nome, (grupo, detalhamento) in CLASSIFICACOES_DESPESAS.items():
    MAPA_7_CATEGORIAS[nome] = {"dre": grupo, "det": detalhamento}

LISTA_7_CATEGORIAS = list(MAPA_7_CATEGORIAS.keys())



def formatar_numero_br(valor):
    """Formata número no padrão brasileiro: 1.234,56."""
    try:
        return f"{float(valor or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "0,00"


def converter_numero_br(valor):
    """Aceita números digitados como 1234,56 ou 1.234,56."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().replace("R$", "").replace(" ", "")
    if not texto:
        return 0.0
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return 0.0
MODELO_GEMINI = "gemini-3.8-flash"


# ----------------- BASE DE DADOS PERSISTENTE (SUPABASE) -----------------
def conectar_db():
    """Abre uma conexão nova para cada operação, evitando conexões expiradas."""
    try:
        url = st.secrets["DATABASE_URL"]
    except (KeyError, FileNotFoundError):
        st.error("DATABASE_URL não configurada nos Secrets do Streamlit.")
        st.stop()
    if not str(url).startswith(("postgresql://", "postgres://")):
        st.error("DATABASE_URL inválida: deve começar com postgresql://")
        st.stop()
    return psycopg2.connect(str(url), connect_timeout=12, sslmode="require")


def verificar_banco():
    """Confere conexão e estrutura sem modificar dados existentes."""
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.notas'), to_regclass('public.lancamentos_dre')")
                tabelas = cur.fetchone()
                if not all(tabelas):
                    st.error("Tabelas não encontradas no Supabase. Confira o SQL da etapa anterior.")
                    st.stop()
    except Exception as erro:
        st.error("Não foi possível conectar ao Supabase. Confira DATABASE_URL, senha e Session pooler.")
        st.caption(f"Detalhe técnico: {type(erro).__name__}")
        st.stop()


verificar_banco()

MESES_DISPONIVEIS = [
    "2026-09", "2026-10", "2026-11", "2026-12",
    "2027-01", "2027-02", "2027-03", "2027-04", "2027-05", "2027-06",
    "2027-07", "2027-08", "2027-09", "2027-10", "2027-11", "2027-12",
]
NOMES_MESES = {
    "2026-09": "Setembro / 2026", "2026-10": "Outubro / 2026", "2026-11": "Novembro / 2026", "2026-12": "Dezembro / 2026",
    "2027-01": "Janeiro / 2027", "2027-02": "Fevereiro / 2027", "2027-03": "Março / 2027",
    "2027-04": "Abril / 2027", "2027-05": "Maio / 2027", "2027-06": "Junho / 2027",
    "2027-07": "Julho / 2027", "2027-08": "Agosto / 2027", "2027-09": "Setembro / 2027",
    "2027-10": "Outubro / 2027", "2027-11": "Novembro / 2027", "2027-12": "Dezembro / 2027",
}

# Exige escolha explícita em cada nova sessão: nunca assume setembro ou outro mês.
mes_ativo = st.sidebar.selectbox(
    "📅 Escolha o mês de trabalho (obrigatório):",
    options=MESES_DISPONIVEIS,
    index=None,
    placeholder="Selecione o mês antes de continuar",
    format_func=lambda m: NOMES_MESES[m],
    key="mes_trabalho_selecionado",
)
if mes_ativo is None:
    st.warning("⚠️ Selecione primeiro o mês de trabalho no menu lateral. Nenhum lançamento pode ser salvo antes disso.")
    st.stop()

st.sidebar.success(f"📅 Mês selecionado: {NOMES_MESES[mes_ativo]}")


# CMV por inventário: valores calculados, nunca duplicados em ajustes_dre.
CONTAS_CMV = {"CMV Consolidado": "Total"}
CATEGORIAS_CMV = {
    "Demais Alimentos": "Alimentos", "Pratos da Campanha": "Alimentos", "Horte": "Horte",
    "Bebidas": "Bebidas", "Descartáveis": "Descartáveis",
}
GRUPOS_CMV = ("Alimentos", "Horte", "Bebidas", "Descartáveis")


def mes_anterior(mes):
    ano, numero = map(int, mes.split("-"))
    return f"{ano - 1:04d}-12" if numero == 1 else f"{ano:04d}-{numero - 1:02d}"


def preparar_saldos_iniciais():
    """Preserva saldos antigos e permite um único saldo inicial consolidado."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS saldos_iniciais_cmv (
                mes_referencia TEXT NOT NULL,
                categoria TEXT NOT NULL,
                valor NUMERIC(15,2) NOT NULL CHECK (valor >= 0),
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (mes_referencia, categoria)
            )""")
            cur.execute("""ALTER TABLE saldos_iniciais_cmv DROP CONSTRAINT IF EXISTS saldos_iniciais_cmv_categoria_check""")
        conn.commit()


def consultar_saldos_iniciais(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT categoria, valor FROM saldos_iniciais_cmv WHERE mes_referencia=%s", (mes,))
            return {categoria: float(valor) for categoria, valor in cur.fetchall()}


def salvar_saldos_iniciais(mes, valor):
    if not 0 <= valor < float('inf'):
        raise ValueError('Informe um valor inicial válido e não negativo.')
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM inventarios WHERE mes_referencia=%s FOR UPDATE", (mes,))
            inv = cur.fetchone()
            if inv and inv[0] == 'FECHADO':
                raise ValueError('Reabra o inventário para alterar o estoque inicial.')
            cur.execute("""INSERT INTO saldos_iniciais_cmv (mes_referencia,categoria,valor)
                VALUES (%s,'Total',%s) ON CONFLICT (mes_referencia,categoria)
                DO UPDATE SET valor=EXCLUDED.valor, atualizado_em=NOW()""", (mes,round(valor,2)))
        conn.commit()


def calcular_valor_inventario(cur, inv_id, referencia):
    """Apura valores por grupo e exige contagem/custo para itens ativos de CMV."""
    cur.execute("""SELECT p.produto,p.categoria,p.ativo,ii.quantidade,
                          ii.custo_unitario,p.preco_unitario
                   FROM produtos_inventario p
                   LEFT JOIN inventario_itens ii ON ii.produto_id=p.id AND ii.inventario_id=%s
                   WHERE p.ativo=TRUE OR ii.id IS NOT NULL""", (inv_id,))
    totais = {grupo: 0.0 for grupo in GRUPOS_CMV}
    for nome, categoria, ativo, quantidade, custo, preco in cur.fetchall():
        if categoria not in CATEGORIAS_CMV:
            if ativo and (categoria is None or categoria == 'Não classificado'):
                raise ValueError(f"Classifique o produto '{nome}' antes de apurar o CMV.")
            continue
        if quantidade is None:
            if ativo:
                raise ValueError(f"Falta contagem de '{nome}' em {referencia}. Informe 0 quando não houver estoque.")
            continue
        # Registros antigos podem ter custo_unitario igual a zero, embora
        # o cadastro do produto já tenha um preço válido.
        custo_num = float(custo) if custo is not None else 0.0
        preco_num = float(preco) if preco is not None else 0.0
        custo_final = custo_num if math.isfinite(custo_num) and custo_num > 0 else preco_num
        if float(quantidade) != 0 and (not math.isfinite(custo_final) or custo_final <= 0):
            raise ValueError(f"Informe custo unitário válido para '{nome}' em {referencia}.")
        totais[CATEGORIAS_CMV[categoria]] += float(quantidade) * (custo_final if math.isfinite(custo_final) else 0.0)
    return totais


def apurar_cmv_automatico(mes):
    """CMV consolidado: saldo inicial total + compras elegíveis - estoque final total."""
    anterior = mes_anterior(mes)
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT categoria,valor FROM saldos_iniciais_cmv WHERE mes_referencia=%s", (mes,))
                manuais = {c:float(v) for c,v in cur.fetchall()}
                cur.execute("SELECT mes_referencia,id,status FROM inventarios WHERE mes_referencia IN (%s,%s)", (anterior,mes))
                inv = {r[0]:(r[1],r[2]) for r in cur.fetchall()}
                if mes not in inv or inv[mes][1] != 'FECHADO':
                    return None, f'Feche o inventário de {mes} para apurar o CMV.'
                if 'Total' in manuais:
                    inicial = manuais['Total']
                elif anterior in inv and inv[anterior][1] == 'FECHADO':
                    inicial = sum(calcular_valor_inventario(cur, inv[anterior][0], anterior).values())
                else:
                    return None, f'Informe o estoque inicial total de {mes} ou feche o inventário de {anterior}.'
                final_por_grupo = calcular_valor_inventario(cur, inv[mes][0], mes)
                final = sum(final_por_grupo.values())
                cur.execute("""SELECT detalhamento,COALESCE(SUM(valor),0)
                               FROM lancamentos_dre WHERE mes_referencia=%s
                               AND detalhamento IN ('Alimentos','Bebidas','Descartáveis')
                               GROUP BY detalhamento""", (mes,))
                compras_por_grupo = {str(k):float(v) for k,v in cur.fetchall()}
                compras = sum(compras_por_grupo.values())
                # O detalhamento 'Alimentos' inclui Horte: não adicionar Horte novamente.
                cur.execute("""SELECT COALESCE(SUM(valor),0) FROM lancamentos_dre
                               WHERE mes_referencia=%s AND classificacao='Horte'
                               AND detalhamento='Alimentos'""", (mes,))
                compras_horte = float(cur.fetchone()[0] or 0)
        return {'CMV Consolidado':round(inicial+compras-final,2),
                'Compras de Horte':round(compras_horte,2),
                'Estoque Inicial':round(inicial,2),
                'Compras Elegíveis':round(compras,2),
                'Estoque Final':round(final,2)}, None
    except ValueError as erro:
        return None,str(erro)


preparar_saldos_iniciais()

def validar_nota_para_gravacao(valor_total, lista_produtos):
    """Valida dados conferidos pelo operador antes de qualquer INSERT."""
    try:
        total = float(valor_total)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("total inválido: informe um valor numérico válido.")
    if not math.isfinite(total) or total <= 0:
        raise ValueError("O total inválido deve ser maior que zero e finito.")
    if not isinstance(lista_produtos, list) or not lista_produtos:
        raise ValueError("A nota precisa conter pelo menos um item.")
    normalizados = []
    for indice, item in enumerate(lista_produtos, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Item {indice} inválido.")
        categoria = str(item.get("Categoria", item.get("Classificacao", ""))).strip()
        if categoria not in MAPA_7_CATEGORIAS:
            raise ValueError(f"Revise a classificação do item {indice}: {categoria or 'não informada'}.")
        nome = str(item.get("Produto", "")).strip()
        if not nome:
            raise ValueError(f"Informe o produto do item {indice}.")
        valor_bruto = item.get("TotalItem", item.get("Total do Item (R$)"))
        try:
            valor = float(valor_bruto)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Valor inválido no item {indice}.")
        if not math.isfinite(valor) or valor <= 0:
            raise ValueError(f"Valor inválido no item {indice}: deve ser maior que zero.")
        normalizados.append((nome.upper(), categoria, round(valor, 2)))
    soma = round(sum(x[2] for x in normalizados), 2)
    if abs(soma - round(total, 2)) > 0.01:
        raise ValueError("O total da nota não confere com a soma dos itens. Revise antes de lançar.")
    return total, normalizados


def normalizar_data_fiscal(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = str(valor or "").strip()
    if not txt:
        return None
    try:
        return date.fromisoformat(txt[:10])
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt[:10], fmt).date()
        except ValueError:
            pass
    return None


def normalizar_identificador_fiscal(valor):
    return re.sub(r"\D", "", str(valor or ""))


def preparar_identificacao_notas():
    # Campos adicionais não alteram os lançamentos financeiros existentes.
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("ALTER TABLE notas ADD COLUMN IF NOT EXISTS numero_nota TEXT")
        cur.execute("ALTER TABLE notas ADD COLUMN IF NOT EXISTS serie_nota TEXT")
        cur.execute("ALTER TABLE notas ADD COLUMN IF NOT EXISTS modelo_nota TEXT")
        cur.execute("ALTER TABLE notas ADD COLUMN IF NOT EXISTS data_emissao DATE")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_notas_identificacao_fiscal ON notas (cnpj, modelo_nota, serie_nota, numero_nota)")


def consultar_nota_duplicada(cnpj, numero, serie, modelo):
    numero = normalizar_identificador_fiscal(numero)
    if not numero:
        return None
    cnpj = normalizar_identificador_fiscal(cnpj)
    serie = normalizar_identificador_fiscal(serie)
    modelo = normalizar_identificador_fiscal(modelo)
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("""SELECT mes_referencia, data_emissao FROM notas
            WHERE regexp_replace(COALESCE(cnpj,''), '[^0-9]', '', 'g')=%s
            AND regexp_replace(COALESCE(numero_nota,''), '[^0-9]', '', 'g')=%s
            AND regexp_replace(COALESCE(serie_nota,''), '[^0-9]', '', 'g')=%s
            AND regexp_replace(COALESCE(modelo_nota,''), '[^0-9]', '', 'g')=%s
            LIMIT 1""", (cnpj, numero, serie, modelo))
        return cur.fetchone()


preparar_identificacao_notas()


def preparar_cadastro_fornecedores_na_transacao(cur):
    """Garante o cadastro disponível mesmo antes de abrir o menu de fornecedores."""
    cur.execute("""CREATE TABLE IF NOT EXISTS cadastro_fornecedores_spoleto (
        id BIGSERIAL PRIMARY KEY, nome TEXT NOT NULL, cnpj TEXT,
        categoria TEXT NOT NULL DEFAULT 'Outros', telefone TEXT, email TEXT,
        observacoes TEXT, ativo BOOLEAN NOT NULL DEFAULT TRUE,
        criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS uq_cadastro_fornecedores_cnpj
        ON cadastro_fornecedores_spoleto (cnpj) WHERE cnpj IS NOT NULL AND ativo""")


def cadastrar_fornecedor_automaticamente(cur, nome, cnpj):
    """Cadastra emitente de nota confirmada, sem duplicar nem alterar cadastros existentes.

    Executa na mesma transação da nota e da DRE. Nunca cadastra nomes genéricos.
    """
    nome = " ".join(str(nome or "").split()).strip()
    cnpj_digitos = re.sub(r"\D", "", str(cnpj or ""))
    if not nome or nome.casefold() in {"fornecedor não identificado", "nao informado", "não informado", "desconhecido"}:
        return "ignorado"
    if len(cnpj_digitos) != 14:
        cnpj_digitos = None

    # Evita cadastros simultâneos duplicados mesmo quando não há CNPJ.
    chave = "fornecedor:" + (cnpj_digitos or nome.casefold())
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (chave,))
    if cnpj_digitos:
        cur.execute("SELECT id FROM cadastro_fornecedores_spoleto WHERE cnpj=%s LIMIT 1", (cnpj_digitos,))
        if cur.fetchone():
            return "existente"
    # Sem CNPJ, ou com CNPJ ainda não encontrado, verifica também o nome.
    cur.execute("SELECT id FROM cadastro_fornecedores_spoleto WHERE lower(trim(nome))=lower(%s) LIMIT 1", (nome,))
    if cur.fetchone():
        return "existente"
    cur.execute("""INSERT INTO cadastro_fornecedores_spoleto
        (nome, cnpj, categoria, observacoes)
        VALUES (%s, %s, 'Outros', 'Cadastrado automaticamente após lançamento de nota digitalizada')
        ON CONFLICT DO NOTHING RETURNING id""", (nome, cnpj_digitos))
    return "criado" if cur.fetchone() else "existente"


def salvar_nota_e_lancar_dre(mes_ref, razao_social, cnpj, valor_total, lista_produtos, data_nota=None, permitir_repetida=False, numero_nota="", serie_nota="", modelo_nota="", cadastrar_emitente=False, dados_boleto=None):
    # Data fiscal escolhida pelo operador; se omitida, usa a data atual.
    if data_nota is None:
        data_nota = date.today()
    elif isinstance(data_nota, datetime):
        data_nota = data_nota.date()
    elif isinstance(data_nota, str):
        data_nota = date.fromisoformat(data_nota)
    if not isinstance(data_nota, date):
        raise ValueError("Data da nota inválida.")
    numero_nota = normalizar_identificador_fiscal(numero_nota)
    serie_nota = normalizar_identificador_fiscal(serie_nota)
    modelo_nota = normalizar_identificador_fiscal(modelo_nota)
    identificacao_fiscal_completa = bool(numero_nota and serie_nota and modelo_nota and normalizar_identificador_fiscal(cnpj))
    # Compras sem documento fiscal podem ser lançadas, sem criar identificação fictícia.
    # Quando houver identificação completa, a proteção fiscal contra duplicidade é obrigatória.
    if data_nota.strftime("%Y-%m") != mes_ref:
        raise ValueError("A data de emissão não pertence ao mês selecionado. Selecione o mês correto antes de lançar.")
    total, normalizados = validar_nota_para_gravacao(valor_total, lista_produtos)
    # Assinatura estável para bloquear uma segunda gravação do mesmo conjunto de itens.
    assinatura = json.dumps({"mes": mes_ref, "cnpj": str(cnpj).strip(),
                            "total": round(total, 2), "itens": sorted(normalizados)},
                           ensure_ascii=False, sort_keys=True)
    chave = hashlib.sha256(assinatura.encode("utf-8")).hexdigest()
    conn = conectar_db()
    try:
        cursor = conn.cursor()
        if identificacao_fiscal_completa:
            # Serializa a identificação fiscal, inclusive entre sessões simultâneas.
            identidade_fiscal = ":".join((normalizar_identificador_fiscal(cnpj), modelo_nota, serie_nota, numero_nota))
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (identidade_fiscal,))
            cursor.execute("""SELECT mes_referencia FROM notas WHERE
                regexp_replace(COALESCE(cnpj,''), '[^0-9]', '', 'g')=%s
                AND regexp_replace(COALESCE(numero_nota,''), '[^0-9]', '', 'g')=%s
                AND regexp_replace(COALESCE(serie_nota,''), '[^0-9]', '', 'g')=%s
                AND regexp_replace(COALESCE(modelo_nota,''), '[^0-9]', '', 'g')=%s LIMIT 1""",
                (normalizar_identificador_fiscal(cnpj), numero_nota, serie_nota, modelo_nota))
            existente = cursor.fetchone()
            if existente:
                raise ValueError(f"Nota fiscal nº {numero_nota}, série {serie_nota}, já lançada no mês {existente[0]}.")
        if not permitir_repetida:
            # Lock transacional impede dois operadores de gravarem simultaneamente a mesma nota.
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (chave,))
            cursor.execute("""SELECT valor_total, itens_json, cnpj FROM notas
                              WHERE mes_referencia=%s AND cnpj=%s AND valor_total=%s""",
                           (mes_ref, cnpj, total))
            for valor_antigo, itens_antigos, cnpj_antigo in cursor.fetchall():
                try:
                    antigos = json.loads(itens_antigos) if isinstance(itens_antigos, str) else itens_antigos
                    _, itens_norm_antigos = validar_nota_para_gravacao(valor_antigo, antigos)
                    if sorted(itens_norm_antigos) == sorted(normalizados):
                        raise ValueError("Esta nota já foi lançada neste mês. Verifique o histórico.")
                except ValueError as erro:
                    if "já foi lançada" in str(erro):
                        raise
                    # Notas históricas incompletas não devem impedir lançamentos novos.
                    continue
        data_registo = datetime.now().strftime("%Y-%m-%d %H:%M")
        itens_json = json.dumps(lista_produtos, ensure_ascii=False)
        cursor.execute("""INSERT INTO notas
            (mes_referencia, data_registo, razao_social, cnpj, valor_total, itens_json,
             numero_nota, serie_nota, modelo_nota, data_emissao)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (mes_ref, data_registo, razao_social, cnpj, total, itens_json, numero_nota, serie_nota, modelo_nota, data_nota))
        totais = {}
        for _, categoria, valor in normalizados:
            totais[categoria] = totais.get(categoria, 0.0) + valor
        data_lancamento = data_nota.isoformat()
        for cat_nome, valor in totais.items():
            cfg = MAPA_7_CATEGORIAS[cat_nome]
            cursor.execute("""INSERT INTO lancamentos_dre
                (mes_referencia, data, fornecedor, descricao, valor, dre, classificacao, detalhamento)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (mes_ref, data_lancamento, razao_social.upper(), cat_nome.upper(),
                 round(valor, 2), cfg["dre"], cat_nome, cfg["det"]))
        for item in lista_produtos:
            prod = str(item.get("Produto", "")).strip().upper()
            categoria = str(item.get("Categoria", item.get("Classificacao", ""))).strip()
            cursor.execute("""INSERT INTO regras_classificacao (produto, categoria)
                VALUES (%s, %s) ON CONFLICT(produto)
                DO UPDATE SET categoria=excluded.categoria""", (prod, categoria))
        # Cadastro automático só depois de a nota passar nas validações e estar pronta
        # para gravação. Se houver rollback, o cadastro também será revertido.
        if cadastrar_emitente:
            preparar_cadastro_fornecedores_na_transacao(cursor)
            cadastrar_fornecedor_automaticamente(cursor, razao_social, cnpj)
        # O boleto opcional é gravado na mesma transação da nota: ou os dois
        # registros são salvos, ou nenhum deles, evitando nota duplicada em retry.
        if dados_boleto:
            fornecedor_boleto_id = int(dados_boleto.get("fornecedor_id") or 0)
            codigo_boleto = re.sub(r"\D", "", str(dados_boleto.get("codigo_barras") or ""))
            linha_boleto = re.sub(r"\D", "", str(dados_boleto.get("linha_digitavel") or ""))
            venc_boleto = dados_boleto.get("vencimento")
            valor_boleto = float(dados_boleto.get("valor") or 0)
            if not fornecedor_boleto_id:
                raise ValueError("Selecione o fornecedor do boleto.")
            if len(codigo_boleto) not in (0, 44) or len(linha_boleto) not in (0, 47, 48):
                raise ValueError("Confira o código de barras (44 dígitos) ou a linha digitável (47/48 dígitos) do boleto.")
            if not codigo_boleto and not linha_boleto:
                raise ValueError("Informe o código de barras ou a linha digitável do boleto.")
            if not venc_boleto or valor_boleto <= 0:
                raise ValueError("Informe vencimento e valor válidos para o boleto.")
            cursor.execute("SELECT id, nome, cnpj FROM cadastro_fornecedores_spoleto WHERE id=%s AND ativo=TRUE", (fornecedor_boleto_id,))
            fornecedor_boleto = cursor.fetchone()
            if not fornecedor_boleto:
                raise ValueError("O fornecedor escolhido para o boleto não está mais ativo. Atualize a tela e selecione novamente.")
            cnpj_boleto = re.sub(r"\D", "", str(fornecedor_boleto[2] or "")) or None
            referencia_boleto = str(dados_boleto.get("descricao") or f"Boleto da nota {numero_nota or ''}").strip()
            arquivo_boleto = dados_boleto.get("arquivo") or None
            nome_arquivo_boleto = None
            if arquivo_boleto:
                extensao = (".png" if arquivo_boleto.startswith(b"\x89PNG\r\n\x1a\n")
                            else ".webp" if arquivo_boleto[8:12] == b"WEBP" else ".jpg")
                nome_arquivo_boleto = f"boleto_nota_{numero_nota or data_nota.strftime('%Y%m%d')}{extensao}"
            cursor.execute("""INSERT INTO boletos_horte_spoleto
                (fornecedor_cnpj, fornecedor_id, fornecedor_nome, descricao, codigo_barras,
                 linha_digitavel, valor, vencimento, observacoes, documento_nome, arquivo_conteudo)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (cnpj_boleto, fornecedor_boleto_id, fornecedor_boleto[1], referencia_boleto,
                 codigo_boleto or None, linha_boleto or None, valor_boleto, venc_boleto,
                 "Boleto cadastrado junto com o lançamento da nota fiscal.",
                 nome_arquivo_boleto, psycopg2.Binary(arquivo_boleto) if arquivo_boleto else None))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def carregar_regras():
    conn = conectar_db()
    try:
        c = conn.cursor()
        c.execute("SELECT produto, categoria FROM regras_classificacao")
        return {row[0]: row[1] for row in c.fetchall()}
    finally:
        conn.close()


def obter_lancamentos_mes(mes_ref):
    conn = conectar_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """SELECT id, data, fornecedor, descricao, valor, dre, classificacao, detalhamento
                   FROM lancamentos_dre WHERE mes_referencia = %s ORDER BY id DESC""",
                (mes_ref,)
            )
            nomes = [col[0] for col in cursor.description]
            linhas = cursor.fetchall()
            resultado = pd.DataFrame(linhas, columns=nomes)
            if not resultado.empty:
                resultado["valor"] = resultado["valor"].astype(float)
            return resultado
    finally:
        conn.close()


def obter_ajustes_dre(mes_ref):
    conn = conectar_db()
    try:
        c = conn.cursor()
        c.execute("SELECT conta, valor FROM ajustes_dre WHERE mes_referencia = %s", (mes_ref,))
        return {row[0]: float(row[1]) for row in c.fetchall()}
    finally:
        conn.close()


def salvar_ajustes_dre(mes_ref, dict_valores):
    conn = conectar_db()
    try:
        c = conn.cursor()
        for conta, val in dict_valores.items():
            c.execute("""
                INSERT INTO ajustes_dre (mes_referencia, conta, valor)
                VALUES (%s, %s, %s)
                ON CONFLICT(mes_referencia, conta) DO UPDATE SET valor=excluded.valor
            """, (mes_ref, conta, float(val)))
        conn.commit()
    finally:
        conn.close()


def gerar_excel_dre(nome_mes, df_dre_completo, df_lancamentos):
    """Exporta DRE e lançamentos com layout profissional e números utilizáveis."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    output = io.BytesIO()
    dre = df_dre_completo.copy()
    # O painel apresenta percentuais como texto ('12.34%'); no Excel devem ser números.
    if "%" in dre.columns:
        dre["%"] = dre["%"].map(
            lambda x: float(str(x).strip().replace("%", "").replace(",", ".")) / 100
            if pd.notna(x) and str(x).strip() else None
        )
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dre.to_excel(writer, sheet_name="DRE_MENSAL", index=False, startrow=3)
        lanc = df_lancamentos.copy()
        lanc.to_excel(writer, sheet_name="LANÇAMENTOS", index=False, startrow=3)
        for nome_aba, dados in (("DRE_MENSAL", dre), ("LANÇAMENTOS", lanc)):
            ws = writer.sheets[nome_aba]
            ncol = max(len(dados.columns), 1)
            ultima = get_column_letter(ncol)
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncol)
            titulo = ws.cell(1, 1)
            titulo.value = "SPOLETO | DRE GERENCIAL" if nome_aba == "DRE_MENSAL" else "SPOLETO | LANÇAMENTOS DO MÊS"
            titulo.font = Font(name="Aptos Display", size=17, bold=True, color="FFFFFF")
            titulo.fill = PatternFill("solid", fgColor="102B51")
            titulo.alignment = Alignment(vertical="center", indent=1)
            ws.row_dimensions[1].height = 39
            ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncol)
            subtitulo = ws.cell(2, 1)
            subtitulo.value = f"Competência: {nome_mes}  |  Valores em R$"
            subtitulo.font = Font(name="Aptos", size=11, italic=True, color="35537A")
            subtitulo.alignment = Alignment(vertical="center", indent=1)
            ws.row_dimensions[2].height = 26
            ws.row_dimensions[3].height = 10
            ws.row_dimensions[4].height = 29
            for cel in ws[4][:ncol]:
                cel.fill = PatternFill("solid", fgColor="1E477C")
                cel.font = Font(name="Aptos", size=11, bold=True, color="FFFFFF")
                cel.alignment = Alignment(vertical="center", indent=1)
            ws.freeze_panes = "B5" if ncol > 1 else "A5"
            ws.sheet_view.showGridLines = False
            ws.auto_filter.ref = f"A4:{ultima}{max(4, ws.max_row)}" if nome_aba == "LANÇAMENTOS" else None
            for col_idx, nome in enumerate(dados.columns, 1):
                coluna = get_column_letter(col_idx)
                if nome_aba == "DRE_MENSAL":
                    largura = 69 if str(nome).upper() == "CONTA" else (21 if str(nome).upper() == "VALOR" else 16)
                else:
                    maior = max([len(str(nome))] + [len(str(v)) for v in dados[nome].dropna().head(300)])
                    largura = min(54, max(16, maior + 4))
                ws.column_dimensions[coluna].width = largura
            for row in ws.iter_rows(min_row=5, max_row=ws.max_row, max_col=ncol):
                indice = row[0].row
                rotulo = str(row[0].value or "").strip()
                separador = not rotulo or set(rotulo) <= set("-_— ")
                destaque = nome_aba == "DRE_MENSAL" and not separador and not rotulo.startswith("•") and not rotulo.startswith("- ") and not rotulo.startswith("(-)") and not rotulo.startswith("  •")
                fundo = "E8F0FB" if destaque else ("F4F7FC" if indice % 2 else "FFFFFF")
                if "RESULTADO FINAL" in rotulo.upper() or "TOTAL GERAL DE DESPESAS" in rotulo.upper():
                    fundo = "D8E8FA"
                for cel in row:
                    cel.fill = PatternFill("solid", fgColor=fundo)
                    cel.font = Font(name="Aptos", size=10, bold=destaque, color="102B51" if destaque else "26364A")
                    cel.alignment = Alignment(vertical="center", indent=1 if cel.column == 1 else 0,
                                              horizontal="left" if cel.column == 1 else "right" if isinstance(cel.value, (int, float)) else "left")
                    cel.border = Border(bottom=Side(style="hair", color="E1E7F0"))
                    if nome_aba == "DRE_MENSAL" and cel.column == 2 and isinstance(cel.value, (int, float)):
                        cel.number_format = '"R$" #,##0.00;[Red]("R$" #,##0.00)'
                    elif nome_aba == "DRE_MENSAL" and cel.column == 3 and isinstance(cel.value, (int, float)):
                        cel.number_format = '0.00%'
                    elif nome_aba == "LANÇAMENTOS" and str(dados.columns[cel.column - 1]).lower() == "valor" and isinstance(cel.value, (int, float)):
                        cel.number_format = '"R$" #,##0.00;[Red]("R$" #,##0.00)'
                ws.row_dimensions[indice].height = 23 if not separador else 12
            ws.print_options.horizontalCentered = True
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.fitToWidth = 1
            ws.print_title_rows = "1:4"
    output.seek(0)
    return output.getvalue()



def carregar_chaves_gemini():
    """Lê chaves dos Secrets sem expor seus valores."""
    chaves = []
    for nome in ("GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4"):
        chave = str(st.secrets.get(nome, "")).strip()
        if chave and chave not in chaves:
            chaves.append(chave)
    # Compatibilidade com a configuração antiga, caso ainda não tenha migrado.
    if not chaves:
        antiga = str(st.secrets.get("GEMINI_API_KEY", "")).strip()
        if antiga:
            chaves.append(antiga)
    return chaves

CHAVES_GEMINI = carregar_chaves_gemini()
if not CHAVES_GEMINI:
    st.error("Configure pelo menos uma chave GEMINI_API_KEY_1 a GEMINI_API_KEY_4 nos Secrets.")
    st.stop()

# Contagem persistente das tentativas feitas PELO APLICATIVO (não é a cota oficial do Google).
def preparar_historico_gemini():
    """Cria a tabela no Supabase, sem alterar as tabelas financeiras."""
    if st.session_state.get("gemini_historico_pronto"):
        return True
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""CREATE TABLE IF NOT EXISTS gemini_uso_app (
                    id BIGSERIAL PRIMARY KEY,
                    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    chave_hash TEXT NOT NULL,
                    modelo TEXT NOT NULL,
                    resultado TEXT NOT NULL,
                    codigo_erro INTEGER
                )""")
                cur.execute("""CREATE INDEX IF NOT EXISTS idx_gemini_uso_app_data
                               ON gemini_uso_app (criado_em)""")
        st.session_state["gemini_historico_pronto"] = True
        return True
    except Exception:
        return False


def registrar_tentativa_gemini(chave, modelo, resultado, codigo=None):
    """Nunca grava a chave real, apenas seu hash. Falha no registro não impede leitura."""
    if not preparar_historico_gemini():
        return
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""INSERT INTO gemini_uso_app
                    (chave_hash, modelo, resultado, codigo_erro)
                    VALUES (%s, %s, %s, %s)""",
                    (hashlib.sha256(chave.encode()).hexdigest(), modelo, resultado, codigo))
    except Exception:
        pass


def mostrar_contador_gemini():
    with st.sidebar.expander("📊 Consumo das APIs Gemini", expanded=False):
        st.caption("Tentativas registradas por este aplicativo no dia de hoje (horário de Brasília). Não é o consumo total oficial do Google.")
        if not preparar_historico_gemini():
            st.warning("Não foi possível preparar o histórico no Supabase. Confira as permissões de criação de tabelas.")
            return
        hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        inicio = datetime(hoje.year, hoje.month, hoje.day, tzinfo=ZoneInfo("America/Sao_Paulo"))
        from datetime import timedelta
        fim = inicio + timedelta(days=1)
        try:
            with conectar_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""SELECT chave_hash, modelo,
                            COUNT(*) AS tentativas,
                            COUNT(*) FILTER (WHERE resultado='sucesso') AS sucessos,
                            COUNT(*) FILTER (WHERE codigo_erro=429) AS limites
                        FROM gemini_uso_app
                        WHERE criado_em >= %s AND criado_em < %s
                        GROUP BY chave_hash, modelo
                        ORDER BY chave_hash, modelo""", (inicio, fim))
                    registros = cur.fetchall()
        except Exception:
            st.warning("Não foi possível consultar o histórico das APIs.")
            return
        mapa = {hashlib.sha256(k.encode()).hexdigest(): f"API {i+1}" for i,k in enumerate(CHAVES_GEMINI)}
        linhas = [{"API": mapa.get(h, "Chave anterior"), "Modelo": m,
                   "Tentativas": int(t), "Sucessos": int(s), "Erros 429": int(l)}
                  for h,m,t,s,l in registros]
        if linhas:
            st.dataframe(pd.DataFrame(linhas), hide_index=True, use_container_width=True)
            st.metric("Tentativas hoje", sum(x["Tentativas"] for x in linhas))
            st.metric("Leituras IA bem-sucedidas", sum(x["Sucessos"] for x in linhas))
        else:
            st.info("Nenhuma chamada de geração registrada hoje.")
        try:
            with conectar_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""SELECT chave_hash, modelo, bloqueado_ate FROM gemini_saude_app
                                   WHERE bloqueado_ate > NOW() ORDER BY bloqueado_ate""")
                    pausadas = cur.fetchall()
        except Exception:
            pausadas = []
        if pausadas:
            st.markdown("**APIs em pausa**")
            st.dataframe(pd.DataFrame([{"API": mapa.get(h, "Chave anterior"), "Modelo": m,
                "Até": ate.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m %H:%M")}
                for h, m, ate in pausadas]), hide_index=True, use_container_width=True)
        if st.button("🔓 Liberar APIs em pausa", key="liberar_apis_gemini", use_container_width=True):
            try:
                with conectar_db() as conn:
                    with conn.cursor() as cur:
                        cur.execute("UPDATE gemini_saude_app SET bloqueado_ate=NULL")
                st.session_state.pop("gemini_bloqueios_por_modelo", None)
                st.session_state.pop("gemini_modelos_cache", None)
                st.success("Pausas removidas. Tente ler a nota novamente.")
            except Exception:
                st.error("Não foi possível liberar as pausas no Supabase.")
        st.caption("O contador começa após instalar esta versão. Para ver cotas e uso de outros aplicativos, consulte o Google AI Studio. Uma tentativa pode falhar sem consumir a cota diária; não é um medidor de saldo restante.")


# Mantém compatibilidade com as chamadas existentes de todas as abas.
api_key = CHAVES_GEMINI[0]

def parse_json_resposta(texto):
    if not texto:
        return None
    if isinstance(texto, (dict, list)):
        return texto
    texto = str(texto).strip()
    try:
        return json.loads(texto)
    except (json.JSONDecodeError, TypeError):
        pass
    # Tenta remover cercas Markdown sem aceitar texto arbitrário como resultado.
    texto_limpo = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto, flags=re.IGNORECASE).strip()
    try:
        return json.loads(texto_limpo)
    except (json.JSONDecodeError, TypeError):
        return None


def numero_seguro(valor, padrao=0.0):
    """Converte números retornados pela IA sem derrubar o processamento."""
    if valor is None or valor == "":
        return padrao
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().replace("R$", "").replace(" ", "")
    # Trata formatos brasileiros como 1.234,56 e formatos como 1234.56.
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return padrao


def aplicar_dicionario_classificacoes(dados):
    """Prioriza regras confirmadas no Supabase sobre sugestões da IA.

    Usa somente correspondência exata normalizada, para não confundir
    produtos semelhantes de fornecedores diferentes.
    """
    if not isinstance(dados, dict) or not isinstance(dados.get("itens"), list):
        return dados
    regras = carregar_regras()
    def normalizar_nome(nome):
        return " ".join(str(nome or "").upper().split())
    regras_norm = {normalizar_nome(nome): categoria for nome, categoria in regras.items()
                   if categoria in LISTA_7_CATEGORIAS}
    corrigidos = 0
    for item in dados["itens"]:
        if not isinstance(item, dict):
            continue
        nome = normalizar_nome(item.get("Produto", item.get("produto", "")))
        categoria = regras_norm.get(nome)
        if categoria:
            if item.get("Categoria") != categoria:
                corrigidos += 1
            item["Categoria"] = categoria
    if corrigidos:
        st.info(f"🧠 Dicionário Inteligente: {corrigidos} classificação(ões) ajustada(s) conforme suas correções salvas.")
    return dados


def validar_e_normalizar_resultado(dados):
    """Valida o JSON da IA e padroniza os itens; não cria itens fictícios."""
    if not isinstance(dados, dict):
        return None, "A IA não retornou um objeto JSON válido."

    itens = dados.get("itens")
    if not isinstance(itens, list):
        return None, "A resposta não contém uma lista de produtos."

    itens_validos = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        produto = str(item.get("Produto") or item.get("produto") or "").strip()
        if not produto:
            continue

        quantidade = numero_seguro(item.get("Quantidade", item.get("quantidade", 0)))
        preco = numero_seguro(item.get("PrecoUnitario", item.get("preco_unitario", 0)))
        total = numero_seguro(item.get("TotalItem", item.get("total_item", 0)))
        if total <= 0 and quantidade > 0 and preco > 0:
            total = quantidade * preco

        categoria = str(item.get("Categoria") or item.get("Classificacao") or item.get("categoria") or "Demais Alimentos").strip()
        if categoria not in LISTA_7_CATEGORIAS:
            categoria = "Demais Alimentos"

        itens_validos.append({
            "Produto": produto,
            "Quantidade": quantidade,
            "Unid": str(item.get("Unid") or item.get("unid") or "UN").strip(),
            "PrecoUnitario": preco,
            "TotalItem": total,
            "Categoria": categoria,
        })

    if not itens_validos:
        return None, "Nenhum produto foi identificado. Confira se o arquivo está legível e tente novamente."

    fornecedor = str(dados.get("razao_social") or dados.get("fornecedor") or "").strip()
    cnpj = str(dados.get("cnpj") or "").strip()
    valor_total = numero_seguro(dados.get("valor_total", dados.get("valorTotal", 0)))

    # Não substitui ausência de valor total pelo somatório sem deixar explícito:
    # se a IA não trouxe o total, o somatório dos itens é uma estimativa útil.
    soma_itens = sum(item["TotalItem"] for item in itens_validos)
    if valor_total <= 0 and soma_itens > 0:
        valor_total = soma_itens

    dados_normalizados = {
        "numero_nota": normalizar_identificador_fiscal(dados.get("numero_nota") or dados.get("nNF")),
        "serie_nota": normalizar_identificador_fiscal(dados.get("serie_nota") or dados.get("serie")),
        "modelo_nota": normalizar_identificador_fiscal(dados.get("modelo_nota") or dados.get("modelo") or dados.get("mod")),
        "data_emissao": (normalizar_data_fiscal(dados.get("data_emissao") or dados.get("dhEmi") or dados.get("dEmi")) or "").isoformat() if normalizar_data_fiscal(dados.get("data_emissao") or dados.get("dhEmi") or dados.get("dEmi")) else "",
        "razao_social": fornecedor or "Fornecedor não identificado",
        "cnpj": cnpj or "Não informado",
        "valor_total": valor_total,
        "itens": itens_validos,
    }
    return aplicar_dicionario_classificacoes(dados_normalizados), None


PROMPT_NOTA = """
Você é um assistente de leitura de documentos fiscais brasileiros.
Leia o documento e extraia somente informações visíveis nele. Nunca invente fornecedor,
CNPJ, produto, quantidade ou preço. Se algum campo não estiver legível, use texto vazio
ou zero para esse campo; não crie produtos fictícios.

Retorne apenas JSON válido neste formato:
{
  "razao_social": "nome do emitente/fornecedor",
  "cnpj": "CNPJ do emitente",
  "valor_total": 0.0,
  "numero_nota": "numero fiscal da nota, apenas digitos",
  "serie_nota": "serie fiscal, apenas digitos",
  "modelo_nota": "55 ou 65 ou outro modelo impresso",
  "data_emissao": "AAAA-MM-DD (data de emissao, nao data da leitura)",
  "itens": [
    {
      "Produto": "nome do produto",
      "Quantidade": 1.0,
      "Unid": "UN",
      "PrecoUnitario": 0.0,
      "TotalItem": 0.0,
      "Categoria": "Demais Alimentos"
    }
  ]
}

Cada produto deve corresponder a uma linha real do documento. Use ponto decimal para números.
Categorias permitidas: utilize apenas uma classificação da lista disponibilizada
pelo aplicativo. Para itens de alimentação, bebidas e descartáveis, mantenha as
categorias de compras correspondentes.
Use "Horte" para hortifrúti. Não confunda valor total da nota com subtotal dos produtos.
Extraia data de EMISSÃO, número, série e modelo fiscal da própria nota. Se ilegíveis, use texto vazio. Nunca use a data atual como data de emissão.
"""


def erro_temporario_gemini(erro):
    """Distingue indisponibilidade temporária de erro de configuração."""
    texto = str(erro).upper()
    return any(marca in texto for marca in (
        "503", "UNAVAILABLE", "HIGH DEMAND", "OVERLOADED",
        "429", "RESOURCE_EXHAUSTED", "RATE LIMIT",
        "500", "INTERNAL SERVER ERROR", "DEADLINE_EXCEEDED", "504",
    ))


def avisar_erro_gemini(erro):
    """Exibe código e motivo sem revelar chave de API."""
    codigo = getattr(erro, "code", None) or getattr(erro, "status_code", None)
    texto = str(erro)
    # Oculta credenciais caso o provedor as inclua no detalhe.
    for chave in CHAVES_GEMINI:
        texto = texto.replace(chave, "[CHAVE_OCULTA]")
    texto = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[CHAVE_OCULTA]", texto)
    texto = texto[:1500]
    if isinstance(erro, RuntimeError):
        # Resumo das tentativas, em linhas que quebram corretamente no celular.
        cabecalho, _, resto = texto.partition(". ")
        st.warning(cabecalho + ".")
        for linha in [x.strip() for x in resto.split(";") if x.strip()]:
            st.markdown(f"- {linha}")
        if "cota diária" in texto:
            st.info("Cota diária esgotada: ela é renovada por volta das 5h (horário de Brasília). "
                    "Se as 4 chaves forem do mesmo projeto do Google, elas dividem a mesma cota.")
        return
    if erro_temporario_gemini(erro) or isinstance(erro, TimeoutError) or "timeout" in type(erro).__name__.lower():
        st.warning("A API Gemini atingiu um limite ou está temporariamente indisponível.")
    else:
        st.error("A API Gemini rejeitou a solicitação. Veja o diagnóstico abaixo.")
    st.markdown(f"**Código:** {codigo or 'não informado'}  \n**Tipo:** {type(erro).__name__}  \n**Detalhe:** {texto}")


def erro_cota_gemini(erro):
    texto = str(erro).upper()
    return any(marca in texto for marca in (
        "429", "RESOURCE_EXHAUSTED", "RATE LIMIT", "QUOTA EXCEEDED"
    ))


def codigo_erro_gemini(erro):
    codigo = getattr(erro, "code", None) or getattr(erro, "status_code", None)
    try:
        return int(codigo)
    except (TypeError, ValueError):
        achado = re.search(r"\b(400|401|403|404|408|429|500|502|503|504)\b", str(erro))
        return int(achado.group(1)) if achado else None


# Ordem fixa de prioridade para TODAS as quatro chaves.
MODELOS_GEMINI_PRIORIDADE = (
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)


def modelos_disponiveis_gemini(cliente):
    """Seleciona somente os três modelos previstos, na ordem de prioridade.

    A lista oficial evita tentar um nome que a chave não anuncia.
    """
    anunciados = set()
    for item in cliente.models.list():
        nome = str(getattr(item, "name", "") or "").removeprefix("models/")
        metodos = (getattr(item, "supported_actions", None)
                   or getattr(item, "supported_generation_methods", None))
        if metodos and not any("generatecontent" in str(m).lower() for m in metodos):
            continue
        anunciados.add(nome)
    return [nome for nome in MODELOS_GEMINI_PRIORIDADE if nome in anunciados]


def _ranking_gemini():
    """Historical performance and persisted cooldowns (never store credentials)."""
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""CREATE TABLE IF NOT EXISTS gemini_saude_app (
                    chave_hash TEXT NOT NULL, modelo TEXT NOT NULL,
                    ultimo_sucesso TIMESTAMPTZ, bloqueado_ate TIMESTAMPTZ,
                    sucessos INTEGER NOT NULL DEFAULT 0,
                    falhas INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(chave_hash, modelo))""")
                cur.execute("""SELECT chave_hash, modelo, sucessos, falhas,
                    COALESCE(EXTRACT(EPOCH FROM ultimo_sucesso),0),
                    COALESCE(EXTRACT(EPOCH FROM bloqueado_ate),0)
                    FROM gemini_saude_app""")
                return {(a,b):(int(c),int(d),float(e),float(f)) for a,b,c,d,e,f in cur.fetchall()}
    except Exception:
        return {}


def _registrar_saude_gemini(chave, modelo, sucesso, espera=0):
    identificador = hashlib.sha256(chave.encode()).hexdigest()
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""INSERT INTO gemini_saude_app
                    (chave_hash,modelo,ultimo_sucesso,bloqueado_ate,sucessos,falhas)
                    VALUES (%s,%s,CASE WHEN %s THEN NOW() ELSE NULL END,
                            CASE WHEN %s > 0 THEN NOW()+(%s * INTERVAL '1 second') ELSE NULL END,
                            %s,%s)
                    ON CONFLICT(chave_hash,modelo) DO UPDATE SET
                    ultimo_sucesso=CASE WHEN %s THEN NOW() ELSE gemini_saude_app.ultimo_sucesso END,
                    bloqueado_ate=CASE WHEN %s > 0 THEN NOW()+(%s * INTERVAL '1 second') ELSE NULL END,
                    sucessos=gemini_saude_app.sucessos+%s,
                    falhas=gemini_saude_app.falhas+%s""",
                    (identificador,modelo,sucesso,espera,espera,int(sucesso),int(not sucesso),
                     sucesso,espera,espera,int(sucesso),int(not sucesso)))
    except Exception:
        pass


MAX_TENTATIVAS_GEMINI = 8


def _segundos_ate_reset_diario():
    """A cota diária do Gemini reinicia à meia-noite do horário do Pacífico."""
    from datetime import timedelta
    agora = datetime.now(ZoneInfo("America/Los_Angeles"))
    amanha = (agora + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return max(300, int((amanha - agora).total_seconds()))


def _classificar_erro_gemini(erro):
    """Retorna (motivo legível, segundos de pausa, gravar pausa no banco)."""
    codigo = codigo_erro_gemini(erro)
    msg = str(erro).upper()
    nome = type(erro).__name__.upper()
    if codigo == 429 or "RESOURCE_EXHAUSTED" in msg:
        if any(t in msg for t in ("PERDAY", "PER_DAY", "PER DAY", "DAILY")):
            return "cota diária esgotada (429)", _segundos_ate_reset_diario(), True
        return "limite por minuto (429)", 65, False
    if codigo in (401, 403) or "API_KEY_INVALID" in msg or "PERMISSION_DENIED" in msg:
        return f"chave inválida ou sem permissão ({codigo or 'auth'})", 3600, True
    if codigo == 404:
        return "modelo indisponível para esta chave (404)", 86400, True
    if codigo == 400:
        return "requisição recusada (400)", 0, False
    if codigo in (500, 502, 503, 504) or "UNAVAILABLE" in msg or "OVERLOADED" in msg:
        return f"servidor do Google sobrecarregado ({codigo or 503})", 45, False
    if codigo == 408 or "TIMEOUT" in msg or "TIMEOUT" in nome or "DEADLINE" in msg:
        return "tempo de resposta esgotado", 45, False
    if "CONNECT" in nome or "NETWORK" in msg:
        return "falha de conexão", 30, False
    return f"erro {codigo or type(erro).__name__}", 60, False


def chamar_gemini(conteudos, chave):
    """Tenta as chaves/modelos em ordem de confiabilidade, com limite de tentativas.

    Falhas passageiras (503, tempo esgotado, limite por minuto) só pausam a combinação
    nesta sessão; cota diária, chave inválida e modelo inexistente ficam gravados no banco.
    """
    estado = st.session_state
    cache = estado.setdefault('gemini_modelos_cache', {})
    bloqueios = estado.setdefault('gemini_bloqueios_por_modelo', {})
    historico = _ranking_gemini()
    agora = time.time()
    leitura_fiscal = any(isinstance(c, str) and 'Você é um assistente de leitura de documentos fiscais brasileiros' in c for c in conteudos)
    candidatos, proxima_liberacao = [], None
    for indice, chave_atual in enumerate(CHAVES_GEMINI):
        h = hashlib.sha256(chave_atual.encode()).hexdigest()
        for prioridade, modelo in enumerate(MODELOS_GEMINI_PRIORIDADE):
            sucessos, falhas, ultimo, bloqueado = historico.get((h, modelo), (0, 0, 0, 0))
            ate = max(bloqueado, bloqueios.get(f'{h}:{modelo}', 0))
            if ate > agora:
                proxima_liberacao = ate if proxima_liberacao is None else min(proxima_liberacao, ate)
                continue
            pontuacao = (int(ultimo > agora - 86400) * 100000 +
                         (sucessos / (sucessos + falhas + 1)) * 1000 +
                         min(ultimo, agora) / 1e8 - prioridade * 0.1)
            candidatos.append((-pontuacao, indice, modelo, chave_atual, h))
    candidatos.sort()
    if not candidatos:
        hora = (datetime.fromtimestamp(proxima_liberacao, ZoneInfo("America/Sao_Paulo")).strftime('%H:%M')
                if proxima_liberacao else "em instantes")
        raise RuntimeError(f"Todas as APIs Gemini estão em pausa até {hora}. "
                           "Aguarde ou use '🔓 Liberar APIs em pausa' no menu lateral (Consumo das APIs Gemini).")
    falhas_resumo, respostas_invalidas, tentativas = [], 0, 0
    for _, indice, modelo, chave_atual, h in candidatos:
        if tentativas >= MAX_TENTATIVAS_GEMINI:
            break
        try:
            cliente = genai.Client(api_key=chave_atual,
                http_options=types.HttpOptions(timeout=90000,
                    retry_options=types.HttpRetryOptions(attempts=1)))
            registro = cache.get(h, {})
            if registro.get('ate', 0) <= time.time():
                try:
                    modelos = modelos_disponiveis_gemini(cliente)
                    cache[h] = {'modelos': modelos, 'ate': time.time() + 900}
                except Exception:
                    modelos = None  # falha ao listar não impede a geração
            else:
                modelos = registro.get('modelos')
            if modelos is not None and modelo not in modelos:
                _registrar_saude_gemini(chave_atual, modelo, False, 86400)
                continue
            tentativas += 1
            resposta = cliente.models.generate_content(model=modelo, contents=conteudos,
                config=types.GenerateContentConfig(response_mime_type='application/json'))
            resultado = parse_json_resposta(resposta.text if resposta else None)
            if resultado is None or (leitura_fiscal and validar_e_normalizar_resultado(resultado)[0] is None):
                # A API funcionou; o problema costuma ser a imagem. Não pausa a chave.
                registrar_tentativa_gemini(chave_atual, modelo, 'erro')
                respostas_invalidas += 1
                falhas_resumo.append(f'API {indice+1}/{modelo}: resposta sem itens válidos')
                if respostas_invalidas >= 2:
                    raise RuntimeError("A IA respondeu, mas não encontrou produtos legíveis no documento. "
                                       "Tire outra foto, com a nota inteira, reta e bem iluminada.")
                continue
            registrar_tentativa_gemini(chave_atual, modelo, 'sucesso')
            _registrar_saude_gemini(chave_atual, modelo, True)
            estado['gemini_indice_ativo'] = indice
            st.success(f'Leitura concluída com API {indice+1}, modelo {modelo}.')
            return resultado
        except RuntimeError as erro:
            if "não encontrou produtos legíveis" in str(erro):
                raise
            falha_atual = erro
        except Exception as erro:
            falha_atual = erro
        else:
            continue
        # O Python apaga 'erro' ao sair do except; por isso usamos 'falha_atual'.
        motivo, espera, persistir = _classificar_erro_gemini(falha_atual)
        registrar_tentativa_gemini(chave_atual, modelo, 'erro', codigo_erro_gemini(falha_atual))
        if espera:
            bloqueios[f'{h}:{modelo}'] = time.time() + espera
            if persistir:
                _registrar_saude_gemini(chave_atual, modelo, False, espera)
        falhas_resumo.append(f'API {indice+1}/{modelo}: {motivo}')
        st.caption(f'API {indice+1}/{modelo}: {motivo}. Tentando próxima opção.')
    raise RuntimeError('Nenhuma combinação Gemini conseguiu ler agora. ' + '; '.join(falhas_resumo[-8:]))


def processar_multiplas_imagens_com_ia(lista_fotos_bytes, chave):
    conteudos = [PROMPT_NOTA + "\nAnalise todas as imagens como páginas da mesma nota, se fizerem parte do mesmo documento."]
    for dados_foto in lista_fotos_bytes:
        # Detecta o tipo real da imagem pelo cabeçalho para não tratar PNG/WebP como JPEG.
        if dados_foto.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif dados_foto.startswith(b"RIFF") and dados_foto[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            mime = "image/jpeg"
        conteudos.append(types.Part.from_bytes(data=dados_foto, mime_type=mime))

    try:
        resultado = chamar_gemini(conteudos, chave)
        normalizado, erro = validar_e_normalizar_resultado(resultado)
        if erro:
            st.error(erro)
            return None
        return normalizado
    except Exception as e:
        avisar_erro_gemini(e)
        return None


def processar_pdf_com_ia(arquivo_bytes, nome_arq, chave):
    """Envia o PDF original para a IA, inclusive quando é um PDF digitalizado."""
    try:
        conteudos = [
            PROMPT_NOTA + f'\nAnalise o arquivo PDF chamado "{nome_arq}". Extraia os dados de todas as páginas.'
            ,
            types.Part.from_bytes(data=arquivo_bytes, mime_type="application/pdf"),
        ]
        resultado = chamar_gemini(conteudos, chave)
        normalizado, erro = validar_e_normalizar_resultado(resultado)
        if erro:
            st.error(erro)
            return None
        return normalizado
    except Exception as e:
        avisar_erro_gemini(e)
        return None


def processar_texto_com_ia(texto, nome_arq, chave):
    if not texto or not texto.strip():
        st.warning("O arquivo não contém texto extraível. Se for um PDF digitalizado, a leitura direta do PDF será usada.")
        return None
    prompt = (
        PROMPT_NOTA
        + f'\nAnalise o texto extraído do arquivo "{nome_arq}". '
        + "Extraia cada linha de produto visível. Não invente informações.\nTEXTO:\n"
        + texto[:30000]
    )
    try:
        resultado = chamar_gemini([prompt], chave)
        normalizado, erro = validar_e_normalizar_resultado(resultado)
        if erro:
            st.error(erro)
            return None
        return normalizado
    except Exception as e:
        avisar_erro_gemini(e)
        return None


def categorizar_nomes_xml(nomes, chave):
    regras = carregar_regras()
    regras_norm = {" ".join(str(n).upper().split()): c for n, c in regras.items()
                   if c in LISTA_7_CATEGORIAS}
    mapa = {n: regras_norm[" ".join(n.upper().split())] for n in nomes
            if " ".join(n.upper().split()) in regras_norm}
    faltam = [n for n in nomes if " ".join(n.upper().split()) not in regras_norm]
    if faltam:
        try:
            prompt = f"""
Classifique cada produto estritamente entre {json.dumps(LISTA_7_CATEGORIAS, ensure_ascii=False)}.
Use somente as categorias fornecidas. Retorne apenas JSON no formato
{{"nome exato do produto": "Categoria"}}.
Produtos: {json.dumps(faltam, ensure_ascii=False)}
"""
            resposta = chamar_gemini([prompt], chave)
            if isinstance(resposta, dict):
                for nome, categoria in resposta.items():
                    if categoria in LISTA_7_CATEGORIAS:
                        mapa[nome] = categoria
        except Exception as e:
            st.warning(f"Não foi possível classificar alguns produtos do XML; eles ficarão em Demais Alimentos. Detalhe: {e}")
    return mapa


# ----------------- GERENCIAMENTO DE SESSÃO -----------------
if "fotos_acumuladas" not in st.session_state:
    st.session_state.fotos_acumuladas = []
if "dados_extraidos" not in st.session_state:
    st.session_state.dados_extraidos = None
if "uploader_key" not in st.session_state:
    st.session_state.uploader_key = 0
if "fila_notas_individuais" not in st.session_state:
    st.session_state.fila_notas_individuais = []
if "falhas_notas_lote" not in st.session_state:
    st.session_state.falhas_notas_lote = []


def resetar_processamento_nota():
    st.session_state.fotos_acumuladas = []
    st.session_state.dados_extraidos = None
    st.session_state.pop("nota_origem_manual", None)
    st.session_state.uploader_key += 1


def avancar_fila_notas():
    """Abre a próxima nota já extraída; nunca mistura fornecedores ou itens."""
    fila = st.session_state.fila_notas_individuais
    if fila:
        proxima = fila.pop(0)
        st.session_state.pop("nota_origem_manual", None)
        st.session_state.dados_extraidos = proxima["dados"]
        st.session_state["nome_nota_ativa"] = proxima["nome"]
        st.session_state.uploader_key += 1
    else:
        resetar_processamento_nota()
        st.session_state.pop("nome_nota_ativa", None)


def processar_documento_fiscal_individual(doc, api_key):
    """Processa um arquivo por vez; retorna a nota, sem gravar ou misturar fornecedores."""
    ext = doc.name.rsplit(".", 1)[-1].lower()
    resultado_documento = None
    if ext == "xml":
        try:
            data = xmltodict.parse(doc.getvalue())
            raiz = data.get("nfeProc", data)
            inf = raiz.get("NFe", {}).get("infNFe", {})
            if not inf:
                raise ValueError("O XML não parece conter uma NF-e no formato esperado.")
            emit = inf.get("emit", {})
            tot = inf.get("total", {}).get("ICMSTot", {})
            det = inf.get("det", [])
            if isinstance(det, dict):
                det = [det]
            nomes = [i.get("prod", {}).get("xProd", "") for i in det]
            mapa = categorizar_nomes_xml(nomes, api_key)
            itens_x = []
            for i in det:
                p = i.get("prod", {})
                nome = p.get("xProd", "").strip()
                if not nome:
                    continue
                itens_x.append({
                    "Categoria": mapa.get(nome, "Demais Alimentos"),
                    "Produto": nome,
                    "Quantidade": numero_seguro(p.get("qCom")),
                    "Unid": p.get("uCom", "UN"),
                    "PrecoUnitario": numero_seguro(p.get("vUnCom")),
                    "TotalItem": numero_seguro(p.get("vProd")),
                })
            if not itens_x:
                raise ValueError("Nenhum produto foi encontrado no XML.")
            total_xml = numero_seguro(tot.get("vNF"))
            soma_produtos_xml = round(sum(item["TotalItem"] for item in itens_x), 2)
            if abs(total_xml - soma_produtos_xml) > 0.01:
                st.warning(
                    f"O total fiscal do XML (R$ {formatar_numero_br(total_xml)}) difere "
                    f"da soma dos produtos (R$ {formatar_numero_br(soma_produtos_xml)}). "
                    "Confira descontos, fretes e outros valores antes de confirmar."
                )
            ide = inf.get("ide", {})
            resultado_documento = {
                "numero_nota": str(ide.get("nNF", "")),
                "serie_nota": str(ide.get("serie", "")),
                "modelo_nota": str(ide.get("mod", "")),
                "data_emissao": str(ide.get("dhEmi") or ide.get("dEmi") or "")[:10],
                "razao_social": emit.get("xNome", "Fornecedor não identificado"),
                "cnpj": emit.get("CNPJ") or emit.get("CPF") or "Não informado",
                "valor_total": total_xml,
                "itens": itens_x,
            }
            return aplicar_dicionario_classificacoes(resultado_documento)
        except Exception as e:
            st.error(f"Erro ao ler XML: {e}")

    elif ext == "pdf":
        try:
            bytes_pdf = doc.getvalue()
            # Tenta primeiro a leitura direta por visão da IA. Isso também permite PDFs digitalizados.
            with st.spinner("🤖 Analisando o PDF e extraindo os produtos..."):
                res_pdf = processar_pdf_com_ia(bytes_pdf, doc.name, api_key)

            # Se o modelo/endpoint não aceitar PDF, tenta o texto extraído como alternativa.
            if not res_pdf and not st.session_state.get("gemini_ultima_falha_servico", False):
                try:
                    reader = pypdf.PdfReader(io.BytesIO(bytes_pdf))
                    texto_pdf = "\n".join(page.extract_text() or "" for page in reader.pages)
                    if texto_pdf.strip():
                        with st.spinner("Tentando novamente usando o texto extraído do PDF..."):
                            res_pdf = processar_texto_com_ia(texto_pdf, doc.name, api_key)
                except Exception as e:
                    st.warning(f"Não foi possível extrair texto alternativo do PDF: {e}")

            if not res_pdf:
                st.info("A IA não conseguiu ler o PDF. Tentando extração fiscal local...")
                try:
                    res_pdf = ler_pdf(bytes_pdf, carregar_regras())
                    st.warning("Leitura local: confira todos os itens e compare o total com a nota original antes de salvar.")
                except Exception as erro_fallback:
                    st.warning(f"Leitor fiscal local não concluiu a leitura: {erro_fallback}")
            if res_pdf:
                resultado_documento = aplicar_dicionario_classificacoes(res_pdf)
                st.success(f"PDF lido: {len(res_pdf['itens'])} produto(s) identificado(s).")
                return resultado_documento
            else:
                st.error("Não foi possível identificar produtos válidos nesse PDF. Nenhum item fictício foi criado. Confira a qualidade do documento e tente novamente.")
        except Exception as e:
            st.error(f"Erro ao processar PDF: {e}")

    elif ext in ["xlsx", "xls"]:
        try:
            df_planilha = pd.read_excel(doc)
            if df_planilha.empty:
                raise ValueError("A planilha está vazia.")
            texto_excel = df_planilha.head(100).to_string(index=False)
            res_xl = processar_texto_com_ia(texto_excel, doc.name, api_key)
            if res_xl:
                resultado_documento = res_xl
                st.success(f"Planilha lida: {len(res_xl['itens'])} produto(s) identificado(s).")
                return resultado_documento
            else:
                st.error("Não foi possível identificar produtos válidos na planilha. Nenhum item fictício foi criado.")
        except Exception as e:
            st.error(f"Erro ao ler Excel: {e}")

    return resultado_documento


# ----------------- TAXAS DE CARTÕES POR BANDEIRA -----------------
def preparar_taxas_cartoes():
    """Vendas mensais; percentuais globais por modalidade e bandeira."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS taxas_cartoes_mes (
                mes_referencia TEXT NOT NULL, modalidade TEXT NOT NULL,
                bandeira TEXT NOT NULL, vendas NUMERIC(15,2) NOT NULL DEFAULT 0,
                taxa_percentual NUMERIC(9,4) NOT NULL DEFAULT 0,
                PRIMARY KEY (mes_referencia, modalidade, bandeira),
                CHECK (vendas >= 0), CHECK (taxa_percentual >= 0 AND taxa_percentual <= 100)
            )""")
            cur.execute("""CREATE TABLE IF NOT EXISTS taxas_cartoes_padrao (
                modalidade TEXT NOT NULL, bandeira TEXT NOT NULL,
                taxa_percentual NUMERIC(9,4) NOT NULL CHECK (taxa_percentual BETWEEN 0 AND 100),
                PRIMARY KEY (modalidade, bandeira)
            )""")
            # Migração não destrutiva: taxa do mês mais recente para cada combinação.
            cur.execute("""INSERT INTO taxas_cartoes_padrao(modalidade,bandeira,taxa_percentual)
                SELECT DISTINCT ON (modalidade,bandeira) modalidade,bandeira,taxa_percentual
                FROM taxas_cartoes_mes ORDER BY modalidade,bandeira,mes_referencia DESC
                ON CONFLICT (modalidade,bandeira) DO NOTHING""")

def obter_taxas_cartoes(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT p.modalidade,p.bandeira,COALESCE(m.vendas,0),p.taxa_percentual
                FROM taxas_cartoes_padrao p LEFT JOIN taxas_cartoes_mes m
                  ON m.modalidade=p.modalidade AND m.bandeira=p.bandeira AND m.mes_referencia=%s
                UNION ALL
                SELECT m.modalidade,m.bandeira,m.vendas,m.taxa_percentual
                FROM taxas_cartoes_mes m WHERE m.mes_referencia=%s
                  AND NOT EXISTS (SELECT 1 FROM taxas_cartoes_padrao p
                    WHERE p.modalidade=m.modalidade AND p.bandeira=m.bandeira)
                ORDER BY 1,2""", (mes,mes))
            return [{"Modalidade":m,"Bandeira":b,"Vendas (R$)":float(v),"Taxa (%)":float(t)} for m,b,v,t in cur.fetchall()]

def totais_taxas_cartoes(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT m.modalidade,COALESCE(SUM(ROUND(m.vendas *
                COALESCE(p.taxa_percentual,m.taxa_percentual)/100,2)),0)
                FROM taxas_cartoes_mes m LEFT JOIN taxas_cartoes_padrao p
                  ON p.modalidade=m.modalidade AND p.bandeira=m.bandeira
                WHERE m.mes_referencia=%s GROUP BY m.modalidade""", (mes,))
            return {m:float(v) for m,v in cur.fetchall()}

def salvar_taxas_cartoes(mes, linhas):
    chaves=set()
    registros=[]
    for linha in linhas:
        modalidade=str(linha['Modalidade']).strip()
        bandeira=str(linha['Bandeira']).strip()
        vendas=converter_numero_br(linha['Vendas (R$)'])
        taxa=converter_numero_br(linha['Taxa (%)'])
        if modalidade not in ('Crédito','Débito','Pix','Voucher') or not bandeira or not math.isfinite(vendas) or not math.isfinite(taxa) or vendas<0 or not 0<=taxa<=100:
            raise ValueError('Revise modalidade, bandeira, vendas e taxa (0 a 100%).')
        chave=(modalidade,bandeira.casefold())
        if chave in chaves: raise ValueError('Bandeira repetida na mesma modalidade.')
        chaves.add(chave)
        registros.append((modalidade,bandeira,round(vendas,2),round(taxa,4)))
    with conectar_db() as conn:
        with conn.cursor() as cur:
            # Percentuais compartilhados entre competências; vendas exclusivas do mês.
            for modalidade,bandeira,vendas,taxa in registros:
                cur.execute("""INSERT INTO taxas_cartoes_padrao(modalidade,bandeira,taxa_percentual)
                    VALUES (%s,%s,%s) ON CONFLICT(modalidade,bandeira)
                    DO UPDATE SET taxa_percentual=EXCLUDED.taxa_percentual""", (modalidade,bandeira,taxa))
            cur.execute('DELETE FROM taxas_cartoes_mes WHERE mes_referencia=%s',(mes,))
            for modalidade,bandeira,vendas,taxa in registros:
                cur.execute("""INSERT INTO taxas_cartoes_mes
                    (mes_referencia,modalidade,bandeira,vendas,taxa_percentual)
                    VALUES (%s,%s,%s,%s,%s)""",(mes,modalidade,bandeira,vendas,taxa))

# ----------------- MENSALIDADE DA MAQUININHA (POR MÊS) -----------------
def preparar_mensalidade_maquina():
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS mensalidades_maquinas_mes (
                mes_referencia TEXT NOT NULL,
                operadora TEXT NOT NULL,
                valor NUMERIC(15,2) NOT NULL CHECK (valor >= 0),
                PRIMARY KEY (mes_referencia, operadora)
            )""")

def obter_mensalidades_maquinas(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT operadora, valor FROM mensalidades_maquinas_mes WHERE mes_referencia=%s ORDER BY operadora", (mes,))
            return [{"Operadora / Máquina": op, "Mensalidade (R$)": float(v)} for op, v in cur.fetchall()]

def salvar_mensalidades_maquinas(mes, linhas):
    registros = []
    nomes = set()
    for linha in linhas:
        operadora = str(linha.get("Operadora / Máquina") or "").strip()
        valor = converter_numero_br(linha.get("Mensalidade (R$)"))
        if not operadora or not math.isfinite(valor) or valor < 0:
            raise ValueError("Informe a operadora e uma mensalidade válida (zero ou maior).")
        if operadora.casefold() in nomes:
            raise ValueError("Há uma operadora/máquina repetida. Identifique cada máquina separadamente.")
        nomes.add(operadora.casefold())
        registros.append((mes, operadora, round(valor, 2)))
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM mensalidades_maquinas_mes WHERE mes_referencia=%s", (mes,))
            for registro in registros:
                cur.execute("INSERT INTO mensalidades_maquinas_mes (mes_referencia,operadora,valor) VALUES (%s,%s,%s)", registro)

def total_mensalidades_maquinas(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(SUM(valor),0) FROM mensalidades_maquinas_mes WHERE mes_referencia=%s", (mes,))
            return float(cur.fetchone()[0] or 0)

# ----------------- NAVEGAÇÃO -----------------
opcoes_menu = [("dre", f"📊 DRE Spoleto ({NOMES_MESES[mes_ativo]})"),
    ("graficos", "📈 Dashboard de Gráficos"),
    ("ajustes", "✍️ Ajustes Manuais da DRE"),
    ("financeiro", "💳 Financeiro — Cartões, Pix e Voucher"),
    ("notas", "📸 Escanear & Alimentar Nota"),
    ("lancamentos", "📝 Lançamentos do Mês"),
    ("regras", "🧠 Regras Inteligentes"),
    ("contagem", "📋 Contagem de Estoque"),
    ("inventario", "📦 Inventário e Produtos"),
    ("movimentacao", "📦 Movimentação de Produtos"),
    ("fornecedores", "🏢 Cadastro de Fornecedores"),
    ("boletos", "💳 Boletos"),
    ("placar", "📺 Placar da TV")]
permitidos = list(MODULOS_PERMISSOES) if identidade["admin"] else identidade["permissoes"]
visiveis = [nome for codigo, nome in opcoes_menu if codigo in permitidos]
if identidade["admin"]:
    visiveis.append("🔐 Administração de Usuários")
if not visiveis:
    st.warning("Sua conta não possui módulos liberados. Procure o administrador.")
    st.stop()
menu = st.sidebar.radio("Módulo:", visiveis)

# ----------------- CADASTRO DE FORNECEDORES -----------------
def preparar_cadastro_fornecedores():
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS cadastro_fornecedores_spoleto (
            id BIGSERIAL PRIMARY KEY,
            nome TEXT NOT NULL,
            cnpj TEXT,
            categoria TEXT NOT NULL DEFAULT 'Outros',
            telefone TEXT,
            email TEXT,
            observacoes TEXT,
            ativo BOOLEAN NOT NULL DEFAULT TRUE,
            criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS uq_cadastro_fornecedores_cnpj
                       ON cadastro_fornecedores_spoleto (cnpj) WHERE cnpj IS NOT NULL AND ativo""")

if menu == "🏢 Cadastro de Fornecedores":
    st.title("🏢 Cadastro de Fornecedores")
    st.caption("Cadastre, edite e desative fornecedores. As notas antigas e a DRE não são alteradas.")
    try:
        preparar_cadastro_fornecedores()
        with conectar_db() as conn, conn.cursor() as cur:
            cur.execute("""SELECT id, nome, cnpj, categoria, telefone, email, observacoes, ativo
                           FROM cadastro_fornecedores_spoleto ORDER BY nome, id""")
            fornecedores_cadastrados = cur.fetchall()
    except Exception as erro:
        st.error(f"Não foi possível carregar fornecedores: {erro}")
        st.stop()

    categorias_forn = ["Horte especializado", "Supermercado", "Molhos e alimentos", "Bebidas", "Descartáveis", "Limpeza", "Outros"]
    with st.expander("➕ Cadastrar fornecedor", expanded=not bool(fornecedores_cadastrados)):
        with st.form("form_novo_fornecedor", clear_on_submit=True):
            nome_f = st.text_input("Nome / Razão social *")
            cnpj_f = st.text_input("CNPJ (opcional)")
            categoria_f = st.selectbox("Tipo de fornecedor", categorias_forn)
            telefone_f = st.text_input("Telefone")
            email_f = st.text_input("E-mail")
            obs_f = st.text_area("Observações")
            if st.form_submit_button("Salvar fornecedor", type="primary"):
                digitos = re.sub(r"\D", "", cnpj_f)
                if not nome_f.strip():
                    st.error("Informe o nome do fornecedor.")
                elif digitos and len(digitos) != 14:
                    st.error("O CNPJ deve ter 14 dígitos, ou ficar em branco.")
                else:
                    try:
                        with conectar_db() as conn, conn.cursor() as cur:
                            cur.execute("""INSERT INTO cadastro_fornecedores_spoleto
                                (nome,cnpj,categoria,telefone,email,observacoes)
                                VALUES (%s,%s,%s,%s,%s,%s)""",
                                (nome_f.strip(), digitos or None, categoria_f, telefone_f.strip(), email_f.strip(), obs_f.strip()))
                        st.success("Fornecedor cadastrado com sucesso.")
                        st.rerun()
                    except psycopg2.errors.UniqueViolation:
                        st.error("Já existe um fornecedor ativo com esse CNPJ.")
                    except Exception as erro:
                        st.error(f"Erro ao salvar fornecedor: {erro}")

    busca_f = st.text_input("🔎 Pesquisar fornecedor", placeholder="Nome ou CNPJ")
    mostrar_inativos = st.checkbox("Mostrar fornecedores desativados")
    registros_f = [f for f in fornecedores_cadastrados if (f[7] or mostrar_inativos)
                   and (not busca_f or busca_f.casefold() in str(f[1]).casefold() or busca_f in str(f[2] or ""))]
    st.write(f"{len(registros_f)} fornecedor(es) encontrado(s)")
    if registros_f:
        st.dataframe(pd.DataFrame([{"ID":f[0], "Fornecedor":f[1], "CNPJ":f[2] or "", "Tipo":f[3], "Telefone":f[4] or "", "Ativo":f[7]} for f in registros_f]), use_container_width=True, hide_index=True)
        opcoes_f = {f[0]: f"{f[1]} — ID {f[0]}" for f in registros_f}
        selecionado_f = st.selectbox("Selecione para editar ou desativar", list(opcoes_f), format_func=lambda k: opcoes_f[k])
        f = next(x for x in registros_f if x[0] == selecionado_f)
        with st.form(f"editar_fornecedor_{selecionado_f}"):
            novo_nome = st.text_input("Nome / Razão social", value=f[1])
            novo_cnpj = st.text_input("CNPJ", value=f[2] or "")
            novo_tipo = st.selectbox("Tipo", categorias_forn, index=categorias_forn.index(f[3]) if f[3] in categorias_forn else len(categorias_forn)-1)
            novo_tel = st.text_input("Telefone", value=f[4] or "")
            novo_email = st.text_input("E-mail", value=f[5] or "")
            novo_obs = st.text_area("Observações", value=f[6] or "")
            salvar_f = st.form_submit_button("💾 Salvar alterações", type="primary")
            if salvar_f:
                digitos = re.sub(r"\D", "", novo_cnpj)
                if not novo_nome.strip() or (digitos and len(digitos) != 14):
                    st.error("Informe o nome e um CNPJ válido de 14 dígitos (ou deixe vazio).")
                else:
                    try:
                        with conectar_db() as conn, conn.cursor() as cur:
                            cur.execute("""UPDATE cadastro_fornecedores_spoleto SET nome=%s,cnpj=%s,categoria=%s,
                                telefone=%s,email=%s,observacoes=%s,atualizado_em=NOW() WHERE id=%s""",
                                (novo_nome.strip(), digitos or None, novo_tipo, novo_tel.strip(), novo_email.strip(), novo_obs.strip(), selecionado_f))
                        st.success("Alterações salvas.")
                        st.rerun()
                    except psycopg2.errors.UniqueViolation:
                        st.error("Esse CNPJ já está cadastrado para outro fornecedor ativo.")
                    except Exception as erro:
                        st.error(f"Erro ao atualizar: {erro}")
        if f[7]:
            confirmar_f = st.checkbox("Confirmo a desativação deste fornecedor", key=f"confirma_f_{selecionado_f}")
            if st.button("🗑️ Desativar fornecedor", disabled=not confirmar_f, key=f"desativar_f_{selecionado_f}"):
                with conectar_db() as conn, conn.cursor() as cur:
                    cur.execute("UPDATE cadastro_fornecedores_spoleto SET ativo=FALSE, atualizado_em=NOW() WHERE id=%s", (selecionado_f,))
                st.success("Fornecedor desativado. Histórico preservado.")
                st.rerun()
        else:
            if st.button("♻️ Reativar fornecedor", key=f"reativar_f_{selecionado_f}"):
                try:
                    with conectar_db() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE cadastro_fornecedores_spoleto SET ativo=TRUE, atualizado_em=NOW() WHERE id=%s", (selecionado_f,))
                    st.rerun()
                except psycopg2.errors.UniqueViolation:
                    st.error("Outro fornecedor ativo já utiliza esse CNPJ.")
    else:
        st.info("Nenhum fornecedor encontrado.")

if menu == "🔐 Administração de Usuários":
    st.title("🔐 Administração de Usuários")
    if st.button("↪ Sair do Sistema", key="logout_admin"):
        st.session_state.autenticado = False
        st.session_state.pop("identidade_spoleto", None)
        st.rerun()
    st.caption("Cadastre contas, atribua permissões e bloqueie acessos. As senhas são armazenadas com hash PBKDF2.")
    with st.expander("➕ Cadastrar novo usuário", expanded=False):
        with st.form("criar_usuario"):
            nome_novo = st.text_input("Nome completo")
            login_novo = st.text_input("Login (sem espaços)")
            senha_nova = st.text_input("Senha inicial (mínimo 12 caracteres)", type="password")
            admin_novo = st.checkbox("Administrador geral (acesso total)")
            perms_novas = st.multiselect("Módulos permitidos", list(MODULOS_PERMISSOES), format_func=lambda k: MODULOS_PERMISSOES[k])
            if st.form_submit_button("Criar usuário", type="primary"):
                if not nome_novo.strip() or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,40}", login_novo) or len(senha_nova) < 12:
                    st.error("Informe nome, login de 3 a 40 caracteres e senha de pelo menos 12 caracteres.")
                else:
                    try:
                        with conectar_usuarios() as conn, conn.cursor() as cur:
                            cur.execute("INSERT INTO usuarios_acesso_spoleto (usuario,nome,senha_hash,administrador,permissoes) VALUES (%s,%s,%s,%s,%s::jsonb)", (login_novo, nome_novo.strip(), hash_senha(senha_nova), admin_novo, json.dumps(perms_novas)))
                        st.success("Usuário criado.")
                        st.rerun()
                    except psycopg2.errors.UniqueViolation:
                        st.error("Esse login já existe.")
    with conectar_usuarios() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,usuario,nome,administrador,ativo,permissoes FROM usuarios_acesso_spoleto ORDER BY nome")
        usuarios = cur.fetchall()
    for uid, login, nome, admin, ativo, perms in usuarios:
        with st.expander(f"{'🟢' if ativo else '🔴'} {nome} ({login})"):
            with st.form(f"editar_usuario_{uid}"):
                novo_nome = st.text_input("Nome", value=nome, key=f"nome_{uid}")
                novo_admin = st.checkbox("Administrador", value=admin, key=f"admin_{uid}")
                novo_ativo = st.checkbox("Acesso ativo", value=ativo, key=f"ativo_{uid}")
                novas_perms = st.multiselect("Permissões", list(MODULOS_PERMISSOES), default=[p for p in (perms or []) if p in MODULOS_PERMISSOES], format_func=lambda k: MODULOS_PERMISSOES[k], key=f"perms_{uid}")
                nova_senha = st.text_input("Nova senha (deixe vazio para manter)", type="password", key=f"senha_{uid}")
                if st.form_submit_button("Salvar alterações"):
                    if not novo_nome.strip() or (nova_senha and len(nova_senha) < 12):
                        st.error("Nome obrigatório e nova senha com no mínimo 12 caracteres.")
                    elif login == identidade["usuario"] and (not novo_admin or not novo_ativo):
                        st.error("Não é permitido retirar seu próprio acesso administrativo.")
                    else:
                        with conectar_usuarios() as conn, conn.cursor() as cur:
                            cur.execute("UPDATE usuarios_acesso_spoleto SET nome=%s,administrador=%s,ativo=%s,permissoes=%s::jsonb WHERE id=%s", (novo_nome.strip(), novo_admin, novo_ativo, json.dumps(novas_perms), uid))
                            if nova_senha:
                                cur.execute("UPDATE usuarios_acesso_spoleto SET senha_hash=%s WHERE id=%s", (hash_senha(nova_senha), uid))
                        st.success("Alterações salvas.")
                        st.rerun()
    st.stop()

mostrar_contador_gemini()

st.sidebar.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)
if st.sidebar.button("↪  Sair do Sistema", key="capry_sair", use_container_width=True):
    st.session_state.autenticado = False
    st.rerun()

# ----------------- CONTROLE GERAL DE BOLETOS DE FORNECEDORES -----------------


def preparar_tabela_boletos():
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS boletos_horte_spoleto (
            id BIGSERIAL PRIMARY KEY,
            fornecedor_cnpj TEXT,
            fornecedor_id BIGINT,
            fornecedor_nome TEXT NOT NULL DEFAULT 'Fornecedor',
            descricao TEXT,
            codigo_barras TEXT,
            linha_digitavel TEXT,
            valor NUMERIC(14,2),
            vencimento DATE NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDENTE',
            documento_nome TEXT,
            observacoes TEXT,
            criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            pago_em TIMESTAMPTZ,
            arquivo_conteudo BYTEA
        )""")
        # Compatibilidade com a tabela criada em versões anteriores.
        cur.execute("ALTER TABLE boletos_horte_spoleto ALTER COLUMN fornecedor_cnpj DROP NOT NULL")
        cur.execute("ALTER TABLE boletos_horte_spoleto ADD COLUMN IF NOT EXISTS fornecedor_id BIGINT")
        cur.execute("ALTER TABLE boletos_horte_spoleto ADD COLUMN IF NOT EXISTS arquivo_conteudo BYTEA")
        cur.execute("ALTER TABLE boletos_horte_spoleto ALTER COLUMN fornecedor_nome SET DEFAULT 'Fornecedor'")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_boletos_horte_venc ON boletos_horte_spoleto(vencimento, status)")


def extrair_texto_boleto(arquivo, nome):
    """Extrai texto do PDF quando possível; usa Gemini para ler PDF ou imagem."""
    bruto = arquivo.getvalue()
    texto_pdf = ""
    if nome.lower().endswith('.pdf'):
        try:
            leitor = pypdf.PdfReader(io.BytesIO(bruto))
            texto_pdf = "\n".join((pg.extract_text() or "") for pg in leitor.pages)
        except Exception:
            texto_pdf = ""
    prompt = (f"Leia este boleto bancário e extraia somente dados visíveis. ATENÇÃO: procure o CNPJ do BENEFICIÁRIO / FAVORECIDO / CEDENTE, não o CNPJ do pagador, sacado ou cliente. Não associe o boleto a nenhum fornecedor automaticamente. Responda JSON válido com fornecedor, cnpj (CNPJ do beneficiário, somente números), codigo_barras de 44 dígitos, linha_digitavel de 47 ou 48 dígitos, vencimento YYYY-MM-DD, valor decimal e descricao. Não invente dados; se o CNPJ do beneficiário não estiver visível, deixe cnpj vazio. Texto extraído do PDF: {texto_pdf[:12000]}")
    mime = "application/pdf" if nome.lower().endswith('.pdf') else ("image/png" if nome.lower().endswith('.png') else "image/jpeg")
    # Usa o mesmo mecanismo de contingência do leitor fiscal: tenta as chaves
    # e os modelos Gemini configurados, respeitando bloqueios temporários (503/429).
    conteudos = [
        prompt,
        types.Part.from_bytes(data=bruto, mime_type=mime),
    ]
    dados = chamar_gemini(conteudos, api_key)
    if not isinstance(dados, dict):
        raise ValueError("A IA não retornou os dados do boleto em formato válido. Tente novamente.")
    cnpj = re.sub(r"\D", "", str(dados.get("cnpj", "")))
    # PDFs com camada de texto podem conter o CNPJ mesmo quando a IA não o localiza.
    if not cnpj and texto_pdf:
        candidatos = re.findall(r"(?:\d{2}\.?\d{3}\.?\d{3}[/ ]?\d{4}[- ]?\d{2})", texto_pdf)
        candidatos = [re.sub(r"\D", "", item) for item in candidatos]
        if candidatos:
            # Guarda o primeiro CNPJ encontrado apenas como pista para conferência.
            cnpj = candidatos[0]
    # O CNPJ é apenas uma informação extraída para conferência.
    # A escolha do fornecedor é sempre feita pelo usuário na tela.
    dados["cnpj"] = cnpj
    dados["codigo_barras"] = re.sub(r"\D", "", str(dados.get("codigo_barras", "")))
    dados["linha_digitavel"] = re.sub(r"\D", "", str(dados.get("linha_digitavel", "")))
    if dados["codigo_barras"] and len(dados["codigo_barras"]) != 44:
        dados["codigo_barras"] = ""
    if dados["linha_digitavel"] and len(dados["linha_digitavel"]) not in (47, 48):
        dados["linha_digitavel"] = ""
    return dados


# ----------------- LEITURA DO CÓDIGO DE BARRAS PELA CÂMERA -----------------
def _mod10_boleto(numero):
    soma, peso = 0, 2
    for digito in reversed(numero):
        resultado = int(digito) * peso
        soma += resultado // 10 + resultado % 10
        peso = 1 if peso == 2 else 2
    return (10 - soma % 10) % 10


def _mod11_boleto(numero, bancario):
    soma, peso = 0, 2
    for digito in reversed(numero):
        soma += int(digito) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    if bancario:
        dv = 11 - resto
        return 1 if dv in (0, 10, 11) else dv
    return 0 if resto in (0, 1) else 11 - resto


def _dv_concessionaria(numero, referencia):
    if referencia in "67":
        return _mod10_boleto(numero)
    if referencia in "89":
        return _mod11_boleto(numero, bancario=False)
    return None


def validar_codigo_barras_boleto(codigo):
    """Confere o dígito verificador geral do código de 44 dígitos."""
    if not re.fullmatch(r"\d{44}", codigo or ""):
        return False
    if codigo[0] == "8":  # Concessionárias e tributos
        dv = _dv_concessionaria(codigo[:3] + codigo[4:], codigo[2])
        return dv is not None and dv == int(codigo[3])
    return _mod11_boleto(codigo[:4] + codigo[5:], bancario=True) == int(codigo[4])


def codigo_barras_para_linha(codigo):
    if codigo[0] == "8":
        blocos = [codigo[i:i + 11] for i in range(0, 44, 11)]
        dvs = [_dv_concessionaria(b, codigo[2]) for b in blocos]
        if None in dvs:
            return ""
        return "".join(b + str(dv) for b, dv in zip(blocos, dvs))
    campos = (codigo[0:4] + codigo[19:24], codigo[24:34], codigo[34:44])
    return "".join(c + str(_mod10_boleto(c)) for c in campos) + codigo[4] + codigo[5:19]


def linha_para_codigo_barras(linha):
    if len(linha) == 48:
        return linha[0:11] + linha[12:23] + linha[24:35] + linha[36:47]
    if len(linha) == 47:
        return linha[0:4] + linha[32] + linha[33:47] + linha[4:9] + linha[10:20] + linha[21:31]
    return ""


def valor_vencimento_do_codigo(codigo):
    """Valor e vencimento impressos no código bancário (fator novo ou antigo)."""
    from datetime import timedelta
    if codigo[0] == "8":
        valor = int(codigo[4:15]) / 100 if codigo[2] in "68" else 0.0
        return valor, None
    fator, valor = int(codigo[5:9]), int(codigo[9:19]) / 100
    vencimento = None
    if fator >= 1000:
        candidatos = [date(1997, 10, 7) + timedelta(days=fator), date(2022, 5, 29) + timedelta(days=fator)]
        vencimento = min(candidatos, key=lambda d: abs((d - date.today()).days))
    return valor, vencimento


def _decodificar_codigo_local(dados_imagem):
    """Leitura local opcional (requer pyzbar e libzbar0). Sem a biblioteca, retorna None."""
    try:
        from PIL import Image, ImageOps
        from pyzbar.pyzbar import decode, ZBarSymbol
        imagem = ImageOps.exif_transpose(Image.open(io.BytesIO(dados_imagem))).convert("L")
    except Exception:
        return None
    for angulo in (0, 90):
        tentativa = imagem.rotate(angulo, expand=True) if angulo else imagem
        try:
            simbolos = decode(tentativa, symbols=[ZBarSymbol.I25])
        except Exception:
            return None
        for simbolo in simbolos:
            digitos = re.sub(r"\D", "", simbolo.data.decode("ascii", "ignore"))
            if validar_codigo_barras_boleto(digitos):
                return digitos
    return None


def ler_codigo_boleto_imagem(dados_imagem):
    """Lê o código pela câmera: decodificador local primeiro, Gemini como alternativa."""
    codigo = _decodificar_codigo_local(dados_imagem)
    origem = "leitor local"
    linha = ""
    if not codigo:
        origem = "IA"
        if dados_imagem.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif dados_imagem.startswith(b"RIFF") and dados_imagem[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            mime = "image/jpeg"
        prompt = ("Esta foto mostra um boleto bancário ou de concessionária (pode ser só a área do código de barras). "
                  "Leia os números impressos da linha digitável e/ou do código de barras. Não invente dígitos: "
                  "se algum estiver ilegível, deixe o campo vazio. Responda apenas JSON válido no formato "
                  '{"linha_digitavel": "somente dígitos (47 ou 48)", "codigo_barras": "somente dígitos (44)"}')
        dados = chamar_gemini([prompt, types.Part.from_bytes(data=dados_imagem, mime_type=mime)], api_key)
        if not isinstance(dados, dict):
            raise ValueError("A leitura não retornou um código válido.")
        linha = re.sub(r"\D", "", str(dados.get("linha_digitavel") or ""))
        codigo = re.sub(r"\D", "", str(dados.get("codigo_barras") or ""))
        if len(linha) not in (47, 48):
            linha = ""
        if not validar_codigo_barras_boleto(codigo):
            codigo = ""
        if not codigo and linha:
            convertido = linha_para_codigo_barras(linha)
            codigo = convertido if validar_codigo_barras_boleto(convertido) else ""
    if not codigo:
        return {"codigo_barras": "", "linha_digitavel": linha, "valido": False, "origem": origem}
    valor, vencimento = valor_vencimento_do_codigo(codigo)
    return {"codigo_barras": codigo, "linha_digitavel": linha or codigo_barras_para_linha(codigo),
            "valido": True, "valor": valor, "vencimento": vencimento, "origem": origem}


def pdf_boleto(registro):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.graphics.barcode import createBarcodeDrawing
    from reportlab.graphics import renderPDF
    from reportlab.platypus import Flowable
    saida = io.BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=A4, rightMargin=20*mm, leftMargin=20*mm, topMargin=18*mm, bottomMargin=18*mm)
    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle('TituloCapry', parent=estilos['Title'], textColor=colors.HexColor('#17365D'), fontSize=20, spaceAfter=8)
    story = [Paragraph('CONTROLE DE BOLETO', titulo), Paragraph('Spoleto | Capry Comércio Varejista de Alimentos LTDA', estilos['Normal']), Spacer(1, 12)]
    linhas = [["Fornecedor", registro[2]], ["CNPJ", registro[1]], ["Descrição / referência", registro[3] or "—"], ["Valor", f"R$ {float(registro[6] or 0):,.2f}"], ["Vencimento", registro[7].strftime('%d/%m/%Y')], ["Status", registro[8]], ["Linha digitável", registro[5] or "Não informada"], ["Código de barras", registro[4] or "Não informado"]]
    tabela = Table(linhas, colWidths=[42*mm, 125*mm])
    tabela.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),colors.HexColor('#EAF0F7')),('TEXTCOLOR',(0,0),(0,-1),colors.HexColor('#17365D')),('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#CFD8E3')),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
    story += [tabela, Spacer(1, 18)]
    codigo = registro[4] or ""
    if len(codigo) == 44 and codigo.isdigit():
        story.append(Paragraph('Código de barras', estilos['Heading2']))
        desenho = createBarcodeDrawing('I2of5', value=codigo, barHeight=22*mm, barWidth=0.55, checksum=False, humanReadable=True)
        class BarcodeFlowable(Flowable):
            def __init__(self, drawing):
                Flowable.__init__(self); self.drawing=drawing; self.width=drawing.width; self.height=drawing.height
            def draw(self): renderPDF.draw(self.drawing, self.canv, 0, 0)
        story.append(BarcodeFlowable(desenho))
    story.append(Spacer(1, 10))
    story.append(Paragraph('Confira os dados com o boleto original antes de efetuar o pagamento.', estilos['Italic']))
    doc.build(story)
    return saida.getvalue()


def _status_boleto(r, hoje):
    if r[8] == 'PAGO':
        return "🟢 PAGO"
    return "🔴 VENCIDO" if r[7] < hoje else "🟡 PENDENTE"


def _tabela_boletos_clicavel(registros, hoje, chave):
    """Tabela ordenada por vencimento; clicar numa linha retorna o boleto escolhido."""
    if not registros:
        st.info("Nenhum boleto encontrado com esses filtros.")
        return None
    df = pd.DataFrame([{
        "Fornecedor": r[2], "Referência": r[3] or "—", "Valor (R$)": float(r[6] or 0),
        "Vencimento": r[7], "Status": _status_boleto(r, hoje),
    } for r in registros])
    versao = st.session_state.get("boletos_tabela_versao", 0)
    evento = st.dataframe(
        df, use_container_width=True, hide_index=True,
        on_select="rerun", selection_mode="single-row", key=f"{chave}_{versao}",
        column_config={
            "Valor (R$)": st.column_config.NumberColumn("Valor (R$)", format="R$ %.2f"),
            "Vencimento": st.column_config.DateColumn("Vencimento", format="DD/MM/YYYY"),
        },
    )
    st.caption("👆 Toque ou clique em um boleto da tabela para baixar ou marcar como pago.")
    linhas = evento.selection.rows if evento and evento.selection else []
    return registros[linhas[0]] if linhas else None


def _painel_acoes_boleto(r, hoje, chave):
    """Ações do boleto selecionado na tabela."""
    with st.container(border=True):
        st.markdown(f"#### 💳 {r[2]}")
        st.write(f"**Referência:** {r[3] or '—'}")
        c1, c2, c3 = st.columns(3)
        c1.metric("Valor", f"R$ {formatar_numero_br(r[6])}")
        c2.metric("Vencimento", r[7].strftime('%d/%m/%Y'))
        c3.metric("Situação", _status_boleto(r, hoje))
        if r[8] == 'PAGO' and r[12]:
            st.caption(f"Pago em {r[12].astimezone(ZoneInfo('America/Sao_Paulo')).strftime('%d/%m/%Y %H:%M')}")
        elif r[8] == 'PENDENTE' and r[7] < hoje:
            st.error(f"⚠️ Vencido há {(hoje - r[7]).days} dia(s).")
        if r[5]:
            st.caption("Linha digitável (toque no ícone para copiar)")
            st.code(r[5], language=None)
        elif r[4]:
            st.caption("Código de barras (toque no ícone para copiar)")
            st.code(r[4], language=None)
        b1, b2 = st.columns(2)
        with b1:
            if r[10]:
                nome = r[11] or f"boleto_{r[0]}"
                mime = "application/pdf" if str(nome).lower().endswith('.pdf') else "image/png" if str(nome).lower().endswith('.png') else "image/jpeg"
                st.download_button("⬇️ Baixar boleto original", data=bytes(r[10]), file_name=nome, mime=mime,
                                   key=f"{chave}_baixar_{r[0]}", use_container_width=True, type="primary")
            else:
                st.download_button("⬇️ Baixar ficha do boleto", data=pdf_boleto(r), file_name=f"ficha_boleto_{r[0]}.pdf",
                                   mime="application/pdf", key=f"{chave}_ficha_{r[0]}", use_container_width=True, type="primary")
        with b2:
            if r[8] == 'PENDENTE':
                if st.button("✅ Marcar como pago", key=f"{chave}_pago_{r[0]}", use_container_width=True):
                    with conectar_db() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE boletos_horte_spoleto SET status='PAGO', pago_em=NOW() WHERE id=%s", (r[0],))
                    st.session_state["boletos_tabela_versao"] = st.session_state.get("boletos_tabela_versao", 0) + 1
                    st.session_state["boletos_aviso"] = f"Pagamento registrado: {r[2]} — R$ {formatar_numero_br(r[6])}."
                    st.rerun()
            else:
                if st.button("↩️ Desfazer pagamento", key=f"{chave}_desfazer_{r[0]}", use_container_width=True):
                    with conectar_db() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE boletos_horte_spoleto SET status='PENDENTE', pago_em=NULL WHERE id=%s", (r[0],))
                    st.session_state["boletos_tabela_versao"] = st.session_state.get("boletos_tabela_versao", 0) + 1
                    st.session_state["boletos_aviso"] = "Boleto voltou para pendente."
                    st.rerun()


def mostrar_lista_boletos(fornecedores):
    """Boletos em aberto e histórico completo, sempre por ordem de vencimento."""
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("""SELECT id,fornecedor_cnpj,fornecedor_nome,descricao,codigo_barras,linha_digitavel,valor,
                              vencimento,status,observacoes,arquivo_conteudo,documento_nome,pago_em
                       FROM boletos_horte_spoleto ORDER BY vencimento, id""")
        registros = cur.fetchall()
    hoje = date.today()
    if st.session_state.get("boletos_aviso"):
        st.success(st.session_state.pop("boletos_aviso"))

    aba_aberto, aba_todos = st.tabs(["📌 Em aberto", "📚 Todos os boletos (inclusive pagos)"])

    with aba_aberto:
        pend = [r for r in registros if r[8] == 'PENDENTE']
        vencidos = [r for r in pend if r[7] < hoje]
        proximos = [r for r in pend if 0 <= (r[7] - hoje).days <= 5]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Pendentes", len(pend))
        m2.metric("Vencidos", len(vencidos))
        m3.metric("Vencem em 5 dias", len(proximos))
        m4.metric("Total em aberto", f"R$ {formatar_numero_br(sum(float(r[6] or 0) for r in pend))}")
        if vencidos:
            st.error(f"⚠️ {len(vencidos)} boleto(s) vencido(s), somando R$ {formatar_numero_br(sum(float(r[6] or 0) for r in vencidos))}.")
        elif proximos:
            st.warning("⏰ Existem boletos com vencimento nos próximos 5 dias.")
        escolhido = _tabela_boletos_clicavel(pend, hoje, "tabela_boletos_aberto")
        if escolhido:
            _painel_acoes_boleto(escolhido, hoje, "aberto")

    with aba_todos:
        f1, f2, f3 = st.columns([2, 1, 2])
        with f1:
            opcoes = ["Todos os fornecedores"] + sorted({str(r[2] or 'Fornecedor') for r in registros}, key=str.casefold)
            fornecedor_filtro = st.selectbox("Fornecedor", opcoes, key="filtro_fornecedor_boletos")
        with f2:
            status_filtro = st.selectbox("Situação", ["Todos", "Pendente", "Vencido", "Pago"], key="filtro_status_boletos")
        with f3:
            busca = st.text_input("🔎 Pesquisar", placeholder="Referência, nota ou valor", key="busca_boletos")
        def passa(r):
            if fornecedor_filtro != "Todos os fornecedores" and r[2] != fornecedor_filtro:
                return False
            situacao = _status_boleto(r, hoje).split()[-1].capitalize()
            if status_filtro != "Todos" and situacao != status_filtro:
                return False
            if busca.strip():
                alvo = f"{r[2]} {r[3] or ''} {formatar_numero_br(r[6])} {r[6]}".casefold()
                return busca.strip().casefold() in alvo
            return True
        filtrados = [r for r in registros if passa(r)]
        pagos = [r for r in filtrados if r[8] == 'PAGO']
        t1, t2, t3 = st.columns(3)
        t1.metric("Boletos encontrados", len(filtrados))
        t2.metric("Total pago", f"R$ {formatar_numero_br(sum(float(r[6] or 0) for r in pagos))}")
        t3.metric("Total em aberto", f"R$ {formatar_numero_br(sum(float(r[6] or 0) for r in filtrados if r[8] == 'PENDENTE'))}")
        escolhido = _tabela_boletos_clicavel(filtrados, hoje, "tabela_boletos_todos")
        if escolhido:
            _painel_acoes_boleto(escolhido, hoje, "todos")

    with st.expander("📧 Avisos por e-mail enviados", expanded=False):
        st.caption("Enviados automaticamente por volta das 8h: na véspera e no dia do vencimento de cada boleto pendente.")
        try:
            with conectar_db() as conn, conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.avisos_email_boletos')")
                existe = cur.fetchone()[0]
                avisos = []
                if existe:
                    cur.execute("""SELECT a.enviado_em, a.tipo, a.destino, b.fornecedor_nome, b.valor, b.vencimento
                                   FROM avisos_email_boletos a LEFT JOIN boletos_horte_spoleto b ON b.id=a.boleto_id
                                   ORDER BY a.enviado_em DESC LIMIT 100""")
                    avisos = cur.fetchall()
        except Exception:
            avisos, existe = [], True
            st.warning("Não foi possível consultar o histórico de avisos.")
        if not existe:
            st.info("Nenhum aviso enviado ainda. O histórico aparece depois que o envio automático rodar pela primeira vez.")
        elif avisos:
            st.dataframe(pd.DataFrame([{
                "Enviado em": e.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M"),
                "Aviso": ("No dia" if str(t).startswith("DIA") else "Véspera")
                         + (" (1º aviso)" if str(t).endswith("_1") else " (2º aviso)" if str(t).endswith("_2") else ""),
                "E-mail": d,
                "Fornecedor": f or "—", "Valor (R$)": float(v or 0),
                "Vencimento": venc.strftime("%d/%m/%Y") if venc else "—",
            } for e, t, d, f, v, venc in avisos]), hide_index=True, use_container_width=True,
                column_config={"Valor (R$)": st.column_config.NumberColumn("Valor (R$)", format="R$ %.2f")})


def interface_boletos_horte():
    preparar_tabela_boletos()
    preparar_cadastro_fornecedores()
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, nome, cnpj FROM cadastro_fornecedores_spoleto WHERE ativo=TRUE ORDER BY nome, id")
        fornecedores = cur.fetchall()
    mapa_fornecedores = {int(f[0]): f for f in fornecedores}

    st.markdown("<style>.boleto-hero{padding:24px;border-radius:18px;background:linear-gradient(120deg,#102A43,#245B83);color:white;margin-bottom:18px}.boleto-hero h2{color:white;margin:0}.boleto-hero p{color:#E5EEF7;margin:6px 0 0}</style>", unsafe_allow_html=True)
    st.markdown("<div class='boleto-hero'><h2>💳 Boletos</h2><p>Controle boletos de todos os fornecedores cadastrados, com leitura, vencimentos e comprovantes em um só lugar</p></div>", unsafe_allow_html=True)

    if not st.session_state.get("boletos_modo_cadastro", False):
        if st.button("➕ Cadastrar boletos", type="primary", use_container_width=True, key="abrir_cadastro_boletos"):
            st.session_state["boletos_modo_cadastro"] = True
            st.rerun()
        st.subheader("📚 Boletos cadastrados")
        mostrar_lista_boletos(fornecedores)
        return

    if st.button("⬅️ Voltar para a lista de boletos", key="voltar_lista_boletos"):
        st.session_state["boletos_modo_cadastro"] = False
        st.rerun()
    if not fornecedores:
        st.warning("Cadastre pelo menos um fornecedor em 🏢 Cadastro de Fornecedores antes de lançar boletos.")
        return

    tab_scan, tab_manual = st.tabs(["📷 Escanear boleto", "✍️ Lançamento manual"])
    with tab_scan:
        arquivo = st.file_uploader("Envie o boleto em PDF ou foto", type=["pdf", "png", "jpg", "jpeg"], key="boleto_scan_upload")
        if arquivo and st.button("🔎 Ler dados do boleto", type="primary", use_container_width=True):
            try:
                with st.spinner("Lendo código de barras, valor, vencimento e dados do beneficiário..."):
                    dados = extrair_texto_boleto(arquivo, arquivo.name)
                st.session_state["boleto_lido"] = dados
                st.session_state["boleto_lido_nome"] = arquivo.name
                st.rerun()
            except Exception as erro:
                st.error(f"Não foi possível ler o boleto: {erro}")
        dados = st.session_state.get("boleto_lido")
        if dados:
            st.subheader("Confira os dados identificados")
            st.info("A leitura não escolhe o fornecedor automaticamente. Selecione qualquer fornecedor ativo do seu cadastro antes de salvar o boleto.")
            with st.form("confirmar_boleto_lido"):
                c1, c2 = st.columns(2)
                with c1:
                    fornecedor_id = st.selectbox("Fornecedor", options=list(mapa_fornecedores), format_func=lambda fid: f"{mapa_fornecedores[fid][1]}" + (f" — CNPJ {mapa_fornecedores[fid][2]}" if mapa_fornecedores[fid][2] else ""), key="boleto_fornecedor_scan")
                    cnpj_lido = st.text_input("CNPJ identificado no boleto (informativo)", value=dados.get("cnpj", ""), help="Este campo serve apenas para conferência. Não determina o fornecedor escolhido.")
                    codigo = st.text_input("Código de barras (44 dígitos)", value=dados.get("codigo_barras", ""))
                    linha = st.text_input("Linha digitável", value=dados.get("linha_digitavel", ""))
                with c2:
                    venc_padrao = date.fromisoformat(dados["vencimento"]) if dados.get("vencimento") else date.today()
                    venc = st.date_input("Data de vencimento", value=venc_padrao)
                    valor = st.number_input("Valor (R$)", min_value=0.0, value=float(dados.get("valor") or 0), step=0.01)
                    desc = st.text_input("Descrição / referência", value=dados.get("descricao", ""))
                if st.form_submit_button("💾 Confirmar e salvar boleto", type="primary"):
                    cb = re.sub(r"\D", "", codigo); ld = re.sub(r"\D", "", linha)
                    if len(cb) not in (0, 44) or len(ld) not in (0, 47, 48):
                        st.error("Confira o tamanho do código de barras ou da linha digitável.")
                    elif not cb and not ld:
                        st.error("Informe pelo menos o código de barras ou a linha digitável.")
                    elif valor <= 0:
                        st.error("Informe um valor maior que zero.")
                    else:
                        fornecedor = mapa_fornecedores[int(fornecedor_id)]
                        cnpj_fornecedor = re.sub(r"\D", "", str(fornecedor[2] or "")) or None
                        with conectar_db() as conn, conn.cursor() as cur:
                            cur.execute("INSERT INTO boletos_horte_spoleto (fornecedor_cnpj,fornecedor_id,fornecedor_nome,descricao,codigo_barras,linha_digitavel,valor,vencimento,documento_nome,observacoes,arquivo_conteudo) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", (cnpj_fornecedor, int(fornecedor_id), fornecedor[1], desc, cb or None, ld or None, valor, venc, st.session_state.get("boleto_lido_nome"), f"CNPJ lido no documento: {cnpj_lido or 'não identificado'}", psycopg2.Binary(arquivo.getvalue()) if arquivo else None))
                        st.session_state.pop("boleto_lido", None); st.session_state.pop("boleto_lido_nome", None)
                        st.session_state["boletos_modo_cadastro"] = False
                        st.success("Boleto salvo e vinculado ao fornecedor escolhido!")
                        st.rerun()
    with tab_manual:
        st.caption("Cadastre boletos de qualquer fornecedor ativo. O lançamento manual não cria uma nova nota nem altera o CMV/DRE.")
        with st.form("boleto_manual_form", clear_on_submit=True):
            a, b = st.columns(2)
            with a:
                fornecedor_id_manual = st.selectbox("Fornecedor", options=list(mapa_fornecedores), format_func=lambda fid: f"{mapa_fornecedores[fid][1]}" + (f" — CNPJ {mapa_fornecedores[fid][2]}" if mapa_fornecedores[fid][2] else ""), key="boleto_fornecedor_manual")
                ref = st.text_input("Descrição / número da nota", placeholder="Ex.: Nota já lançada nº 123")
                cod = st.text_input("Código de barras (44 dígitos)")
                linha = st.text_input("Linha digitável (47 ou 48 dígitos)")
            with b:
                venc = st.date_input("Vencimento", value=date.today(), key="boleto_manual_venc")
                valor = st.number_input("Valor do boleto (R$)", min_value=0.0, step=0.01, key="boleto_manual_valor")
                obs = st.text_input("Observações")
            if st.form_submit_button("➕ Cadastrar boleto", type="primary"):
                cb = re.sub(r"\D", "", cod); ld = re.sub(r"\D", "", linha)
                if len(cb) not in (0, 44) or len(ld) not in (0, 47, 48):
                    st.error("Código de barras deve ter 44 dígitos e linha digitável 47 ou 48.")
                elif not cb and not ld:
                    st.error("Informe o código de barras ou a linha digitável.")
                elif valor <= 0:
                    st.error("Informe um valor maior que zero.")
                else:
                    fornecedor = mapa_fornecedores[int(fornecedor_id_manual)]
                    cnpj_fornecedor = re.sub(r"\D", "", str(fornecedor[2] or "")) or None
                    with conectar_db() as conn, conn.cursor() as cur:
                        cur.execute("INSERT INTO boletos_horte_spoleto (fornecedor_cnpj,fornecedor_id,fornecedor_nome,descricao,codigo_barras,linha_digitavel,valor,vencimento,observacoes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", (cnpj_fornecedor, int(fornecedor_id_manual), fornecedor[1], ref, cb or None, ld or None, valor, venc, obs))
                    st.session_state["boletos_modo_cadastro"] = False
                    st.success("Boleto cadastrado manualmente!")
                    st.rerun()


if menu == "💳 Boletos":
    interface_boletos_horte()


# ==============================================================================
# 📺 PLACAR DA TV — equipes, metas e números do dia (o robô GCOM grava as vendas)
# ==============================================================================
SQL_PLACAR = r"""CREATE TABLE IF NOT EXISTS placar_vendas_dia (
    dia DATE PRIMARY KEY, faturamento NUMERIC(14,2) NOT NULL DEFAULT 0, tc INTEGER NOT NULL DEFAULT 0,
    ticket_medio NUMERIC(10,2) NOT NULL DEFAULT 0, adicionais_valor NUMERIC(14,2) NOT NULL DEFAULT 0,
    adicionais_qtd NUMERIC(12,3) NOT NULL DEFAULT 0, atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW());
ALTER TABLE placar_vendas_dia ADD COLUMN IF NOT EXISTS adicionais_itens JSONB NOT NULL DEFAULT '[]'::jsonb;
CREATE TABLE IF NOT EXISTS placar_equipes (
    paridade TEXT PRIMARY KEY CHECK (paridade IN ('PAR','IMPAR')), nome TEXT NOT NULL,
    integrantes TEXT NOT NULL DEFAULT '', atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE TABLE IF NOT EXISTS placar_metas (dia DATE PRIMARY KEY, meta NUMERIC(14,2) NOT NULL);
CREATE TABLE IF NOT EXISTS placar_config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
INSERT INTO placar_equipes (paridade, nome) VALUES ('PAR','Equipe Par'),('IMPAR','Equipe Ímpar') ON CONFLICT DO NOTHING;

-- Única porta pública: a página da TV chama esta função (somente leitura).
CREATE OR REPLACE FUNCTION public.placar_tv() RETURNS json
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $fn$
DECLARE
    hoje date := (now() AT TIME ZONE 'America/Sao_Paulo')::date;
    inicio date := date_trunc('month', (now() AT TIME ZONE 'America/Sao_Paulo'))::date;
    resultado json;
BEGIN
    SELECT json_build_object(
        'agora', now(),
        'dia', hoje,
        'equipe_hoje', CASE WHEN extract(day FROM hoje)::int % 2 = 0 THEN 'PAR' ELSE 'IMPAR' END,
        'meta', COALESCE((SELECT meta FROM placar_metas WHERE dia = hoje),
                         NULLIF((SELECT valor FROM placar_config WHERE chave = 'meta_padrao'), '')::numeric, 0),
        'criterio', COALESCE((SELECT valor FROM placar_config WHERE chave = 'criterio'), 'valor'),
        'titulo', COALESCE((SELECT valor FROM placar_config WHERE chave = 'titulo'), 'Spoleto Capry'),
        'meta_mes', COALESCE(NULLIF((SELECT valor FROM placar_config WHERE chave = 'meta_mes'), '')::numeric, 0),
        'mes', (SELECT json_build_object('faturamento', COALESCE(SUM(faturamento), 0), 'tc', COALESCE(SUM(tc), 0),
                                         'adicionais_valor', COALESCE(SUM(adicionais_valor), 0),
                                         'adicionais_qtd', COALESCE(SUM(adicionais_qtd), 0), 'dias', COUNT(*))
                FROM placar_vendas_dia WHERE dia BETWEEN inicio AND hoje),
        'hoje', (SELECT row_to_json(v) FROM placar_vendas_dia v WHERE dia = hoje),
        'equipes', (SELECT json_agg(json_build_object(
                        'paridade', e.paridade, 'nome', e.nome, 'integrantes', e.integrantes,
                        'valor_mes', COALESCE(s.valor, 0), 'qtd_mes', COALESCE(s.qtd, 0), 'dias', COALESCE(s.dias, 0))
                        ORDER BY e.paridade DESC)
                    FROM placar_equipes e
                    LEFT JOIN (SELECT CASE WHEN extract(day FROM dia)::int % 2 = 0 THEN 'PAR' ELSE 'IMPAR' END AS p,
                                      SUM(adicionais_valor) AS valor, SUM(adicionais_qtd) AS qtd, COUNT(*) AS dias
                               FROM placar_vendas_dia WHERE dia BETWEEN inicio AND hoje GROUP BY 1) s ON s.p = e.paridade),
        'dias_mes', (SELECT COALESCE(json_agg(json_build_object('dia', dia, 'adicionais_valor', adicionais_valor,
                                                               'adicionais_qtd', adicionais_qtd, 'faturamento', faturamento, 'tc', tc)
                                              ORDER BY dia), '[]'::json)
                     FROM placar_vendas_dia WHERE dia BETWEEN inicio AND hoje)
    ) INTO resultado;
    RETURN resultado;
END
$fn$;

-- Fecha o banco para a chave pública (anon): só a função acima fica liberada.
DO $do$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated';
        EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon, authenticated';
        EXECUTE 'REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM anon, authenticated';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM anon, authenticated';
        EXECUTE 'REVOKE ALL ON FUNCTION public.placar_tv() FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.placar_tv() TO anon';
    END IF;
END
$do$;
"""


def preparar_placar():
    """Cria as tabelas do placar, a função pública placar_tv() e fecha o resto do banco
    para a chave pública (anon) do Supabase, que fica visível na página da TV."""
    if st.session_state.get("placar_preparado"):
        return
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute(SQL_PLACAR)
    st.session_state["placar_preparado"] = True


def placar_config():
    with conectar_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT chave, valor FROM placar_config")
        return dict(cur.fetchall())


def placar_salvar_config(valores):
    with conectar_db() as conn, conn.cursor() as cur:
        for chave, valor in valores.items():
            cur.execute("""INSERT INTO placar_config (chave, valor) VALUES (%s,%s)
                           ON CONFLICT (chave) DO UPDATE SET valor=EXCLUDED.valor""", (chave, str(valor)))


def interface_placar_tv():
    st.title("📺 Placar da TV")
    st.caption("Configure aqui o que aparece na TV da loja. As vendas de hoje (balcão) chegam sozinhas pelo Robô GCOM a cada 15 minutos.")
    try:
        preparar_placar()
        cfg = placar_config()
        hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        par_hoje = hoje.day % 2 == 0
        with conectar_db() as conn, conn.cursor() as cur:
            cur.execute("SELECT placar_tv()")
            tv = cur.fetchone()[0] or {}
            cur.execute("SELECT paridade, nome, integrantes FROM placar_equipes")
            equipes = {p: (n, i) for p, n, i in cur.fetchall()}
            cur.execute("SELECT dia, meta FROM placar_metas WHERE dia >= %s ORDER BY dia", (hoje.replace(day=1),))
            metas_dia = cur.fetchall()
    except Exception as erro:
        st.error(f"Não foi possível preparar o placar no banco: {type(erro).__name__}: {erro}")
        return

    # ---------------- Hoje
    st.subheader(f"Hoje, {hoje:%d/%m/%Y}")
    dados_hoje = tv.get("hoje") or {}
    meta = float(tv.get("meta") or 0)
    fat = float(dados_hoje.get("faturamento") or 0)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Faturamento (balcão)", f"R$ {formatar_numero_br(fat)}",
              f"{fat / meta * 100:.0f}% da meta" if meta else None)
    c2.metric("TC", int(dados_hoje.get("tc") or 0))
    c3.metric("Ticket médio", f"R$ {formatar_numero_br(float(dados_hoje.get('ticket_medio') or 0))}")
    c4.metric("Adicionais", f"R$ {formatar_numero_br(float(dados_hoje.get('adicionais_valor') or 0))}",
              f"{float(dados_hoje.get('adicionais_qtd') or 0):.0f} unidades", delta_color="off")
    if meta:
        st.progress(min(fat / meta, 1.0), text=f"Meta do dia: R$ {formatar_numero_br(meta)}")
    else:
        st.info("Sem meta para hoje. Cadastre a meta padrão na aba 🎯 Metas.")
    itens_hoje = dados_hoje.get("adicionais_itens") or []
    if itens_hoje:
        with st.expander(f"⭐ Adicionais vendidos hoje ({len(itens_hoje)} tipos)"):
            st.dataframe(pd.DataFrame([{"Adicional": i.get("produto"), "Quantidade": f"{float(i.get('qtd') or 0):.0f}",
                                        "Valor (R$)": formatar_numero_br(float(i.get("valor") or 0))}
                                       for i in sorted(itens_hoje, key=lambda i: -float(i.get("qtd") or 0))]),
                         hide_index=True, use_container_width=True)
    if dados_hoje.get("atualizado_em"):
        st.caption(f"Última atualização do robô: {str(dados_hoje['atualizado_em'])[11:16]}")
    else:
        st.caption("O robô ainda não mandou as vendas de hoje.")
    mes_tv = tv.get("mes") or {}
    fat_mes, tc_mes = float(mes_tv.get("faturamento") or 0), int(mes_tv.get("tc") or 0)
    meta_mes_tv = float(tv.get("meta_mes") or 0)
    st.markdown(f"**Acumulado do mês** ({int(mes_tv.get('dias') or 0)} dia(s) com venda)")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Faturamento no mês", f"R$ {formatar_numero_br(fat_mes)}",
              f"{fat_mes / meta_mes_tv * 100:.0f}% da meta do mês" if meta_mes_tv else None)
    m2.metric("TC no mês", tc_mes)
    m3.metric("Ticket médio no mês", f"R$ {formatar_numero_br(fat_mes / tc_mes if tc_mes else 0)}")
    m4.metric("Adicionais no mês", f"R$ {formatar_numero_br(float(mes_tv.get('adicionais_valor') or 0))}",
              f"{float(mes_tv.get('adicionais_qtd') or 0):.0f} unidades", delta_color="off")
    nomes = {p: (equipes.get(p) or ("", ""))[0] for p in ("PAR", "IMPAR")}
    st.markdown(f"Hoje joga: **{nomes['PAR' if par_hoje else 'IMPAR']}** (dia {'par' if par_hoje else 'ímpar'}).")
    disputa = tv.get("equipes") or []
    if disputa:
        criterio = tv.get("criterio", "valor")
        st.dataframe(pd.DataFrame([{
            "Equipe": e["nome"], "Dias": "pares" if e["paridade"] == "PAR" else "ímpares",
            "Adicionais no mês (R$)": formatar_numero_br(float(e["valor_mes"] or 0)),
            "Adicionais no mês (qtd)": f"{float(e['qtd_mes'] or 0):.0f}", "Dias com venda": e["dias"],
        } for e in disputa]), hide_index=True, use_container_width=True)
        st.caption("A disputa é decidida pelo " + ("valor em R$" if criterio == "valor" else "número de adicionais vendidos")
                   + " no mês. Troque em ⚙️ Ajustes.")

    aba_eq, aba_meta, aba_aj = st.tabs(["👥 Equipes", "🎯 Metas", "⚙️ Ajustes"])

    with aba_eq:
        st.caption("Uma equipe trabalha nos dias pares e a outra nos ímpares. Coloque um integrante por linha.")
        with st.form("placar_equipes"):
            col_par, col_impar = st.columns(2)
            campos = {}
            for col, paridade, rotulo in ((col_par, "PAR", "Dias pares (2, 4, 6...)"), (col_impar, "IMPAR", "Dias ímpares (1, 3, 5...)")):
                nome_atual, integrantes_atual = equipes.get(paridade, ("", ""))
                with col:
                    st.markdown(f"**{rotulo}**")
                    nome = st.text_input("Nome da equipe", value=nome_atual, key=f"placar_nome_{paridade}", max_chars=40)
                    integrantes = st.text_area("Integrantes (um por linha)", value=integrantes_atual,
                                               key=f"placar_int_{paridade}", height=180)
                    campos[paridade] = (nome.strip(), integrantes)
            if st.form_submit_button("💾 Salvar equipes", type="primary"):
                if not all(n for n, _ in campos.values()):
                    st.error("Dê um nome para as duas equipes.")
                else:
                    with conectar_db() as conn, conn.cursor() as cur:
                        for paridade, (nome, integrantes) in campos.items():
                            limpos = "\n".join(l.strip() for l in integrantes.splitlines() if l.strip())
                            cur.execute("""UPDATE placar_equipes SET nome=%s, integrantes=%s, atualizado_em=NOW()
                                           WHERE paridade=%s""", (nome, limpos, paridade))
                    st.success("Equipes salvas. A TV mostra os nomes novos em até 1 minuto.")
                    st.rerun()

    with aba_meta:
        st.caption("A meta padrão vale para todos os dias. Para um dia diferente (sábado, feriado, promoção), cadastre a meta só daquele dia.")
        with st.form("placar_meta_padrao"):
            padrao = st.number_input("Meta padrão do dia (R$)", min_value=0.0, step=100.0,
                                     value=float(cfg.get("meta_padrao") or 0), format="%.2f")
            meta_mes = st.number_input("Meta do mês (R$) — opcional, deixe 0 para não mostrar", min_value=0.0, step=1000.0,
                                       value=float(cfg.get("meta_mes") or 0), format="%.2f")
            if st.form_submit_button("💾 Salvar metas", type="primary"):
                placar_salvar_config({"meta_padrao": round(padrao, 2), "meta_mes": round(meta_mes, 2)})
                st.success("Metas salvas.")
                st.rerun()
        st.markdown("**Meta de um dia específico**")
        with st.form("placar_meta_dia"):
            cd1, cd2 = st.columns(2)
            dia_meta = cd1.date_input("Dia", value=hoje, format="DD/MM/YYYY")
            valor_meta = cd2.number_input("Meta desse dia (R$)", min_value=0.0, step=100.0, format="%.2f")
            if st.form_submit_button("💾 Salvar meta do dia"):
                with conectar_db() as conn, conn.cursor() as cur:
                    cur.execute("""INSERT INTO placar_metas (dia, meta) VALUES (%s,%s)
                                   ON CONFLICT (dia) DO UPDATE SET meta=EXCLUDED.meta""", (dia_meta, round(valor_meta, 2)))
                st.success(f"Meta de {dia_meta:%d/%m/%Y} salva.")
                st.rerun()
        if metas_dia:
            st.dataframe(pd.DataFrame([{"Dia": d.strftime("%d/%m/%Y"), "Meta (R$)": formatar_numero_br(float(m))}
                                       for d, m in metas_dia]), hide_index=True, use_container_width=True)
            apagar = st.selectbox("Apagar a meta de um dia (volta a valer a padrão)", [None] + [d for d, _ in metas_dia],
                                  format_func=lambda d: "Escolha..." if d is None else d.strftime("%d/%m/%Y"))
            if apagar and st.button("🗑️ Apagar meta deste dia"):
                with conectar_db() as conn, conn.cursor() as cur:
                    cur.execute("DELETE FROM placar_metas WHERE dia=%s", (apagar,))
                st.rerun()

    with aba_aj:
        with st.form("placar_ajustes"):
            titulo = st.text_input("Nome que aparece no topo da TV", value=cfg.get("titulo") or "Spoleto Capry", max_chars=40)
            criterio = st.radio("A disputa das equipes é decidida por", ["valor", "quantidade"],
                                index=0 if cfg.get("criterio", "valor") == "valor" else 1, horizontal=True,
                                format_func=lambda c: "Valor em R$ dos adicionais" if c == "valor" else "Quantidade de adicionais")
            link = st.text_input("Endereço da página da TV (Netlify)", value=cfg.get("link_tv") or "",
                                 placeholder="https://placar-spoleto.netlify.app")
            if st.form_submit_button("💾 Salvar ajustes", type="primary"):
                placar_salvar_config({"titulo": titulo.strip() or "Spoleto Capry", "criterio": criterio, "link_tv": link.strip()})
                st.success("Ajustes salvos.")
                st.rerun()
        if cfg.get("link_tv"):
            st.link_button("📺 Abrir a página da TV", cfg["link_tv"])
        st.caption("Segurança: a página da TV usa a chave pública do Supabase e só consegue ler o placar. "
                   "As outras tabelas (DRE, boletos, usuários) ficam bloqueadas para essa chave.")


if menu == "📺 Placar da TV":
    interface_placar_tv()

# ==============================================================================
# 1. ABA DO DRE OFICIAL
# ==============================================================================
if menu == "💳 Financeiro — Cartões, Pix e Voucher":
    st.title("💳 Financeiro — Cartões, Pix e Voucher")
    st.caption(f"Competência: {NOMES_MESES[mes_ativo]}. Registre vendas mensais de crédito, débito, Pix e voucher. As taxas cadastradas são compartilhadas entre todos os meses. As taxas são despesas, não novo faturamento.")
    try:
        preparar_taxas_cartoes()
        registros = obter_taxas_cartoes(mes_ativo)
        chave_edicao = f"financeiro_editando_{mes_ativo}"
        if chave_edicao not in st.session_state:
            st.session_state[chave_edicao] = False

        st.subheader("📋 Valores cadastrados")
        st.caption("As vendas são exclusivas do mês selecionado. Os percentuais das taxas valem para todos os meses e são reaproveitados automaticamente.")
        if registros:
            exibicao = pd.DataFrame(registros)
            exibicao["Despesa (R$)"] = (
                exibicao["Vendas (R$)"] * exibicao["Taxa (%)"] / 100
            ).round(2)
            st.dataframe(
                exibicao, hide_index=True, use_container_width=True,
                column_config={
                    "Vendas (R$)": st.column_config.NumberColumn("Vendas (R$)", format="R$ %.2f"),
                    "Taxa (%)": st.column_config.NumberColumn("Taxa (%)", format="%.4f%%"),
                    "Despesa (R$)": st.column_config.NumberColumn("Despesa (R$)", format="R$ %.2f"),
                },
            )
            totais = exibicao.groupby("Modalidade")["Despesa (R$)"].sum().to_dict()
            st.markdown("### Resumo das taxas")
            for modalidade in ("Crédito", "Débito", "Pix", "Voucher"):
                st.markdown(
                    f"**{modalidade}:** R$ {formatar_numero_br(totais.get(modalidade, 0))}"
                )
            st.metric("Total de taxas do mês", f"R$ {formatar_numero_br(sum(totais.values()))}")
        else:
            st.info("Nenhuma venda ou taxa cadastrada neste mês. Clique em Cadastrar valores para começar.")

        if not st.session_state[chave_edicao]:
            if st.button("✏️ Alterar valores cadastrados" if registros else "➕ Cadastrar valores",
                         type="primary", key=f"abrir_financeiro_{mes_ativo}"):
                st.session_state[chave_edicao] = True
                st.rerun()
        else:
            st.divider()
            st.subheader("✏️ Editar vendas e taxas")
            st.caption("Altere vendas do mês e taxas globais. Ao salvar uma taxa, ela passa a valer para todos os meses, inclusive os anteriores.")
            linhas = [dict(r) for r in registros]
            if not linhas:
                linhas = [{"Modalidade":m,"Bandeira":b,"Vendas (R$)":0.0,"Taxa (%)":0.0}
                          for m in ("Crédito","Débito") for b in ("Visa","Mastercard","Elo","Amex")]
            if not any(r["Modalidade"] == "Pix" for r in linhas):
                linhas.append({"Modalidade":"Pix","Bandeira":"Pix (QR Code)","Vendas (R$)":0.0,"Taxa (%)":0.0})
            if not any(r["Modalidade"] == "Voucher" for r in linhas):
                linhas.extend({"Modalidade":"Voucher","Bandeira":b,"Vendas (R$)":0.0,"Taxa (%)":0.0}
                             for b in ("Alelo","Ticket","Pluxee","VR","Sodexo"))
            with st.form(f"form_cartoes_{mes_ativo}"):
                editado = st.data_editor(
                    pd.DataFrame(linhas), num_rows="dynamic", hide_index=True,
                    use_container_width=True,
                    column_config={
                        "Modalidade": st.column_config.SelectboxColumn("Modalidade",options=["Crédito","Débito","Pix","Voucher"],required=True),
                        "Bandeira": st.column_config.TextColumn("Bandeira",required=True),
                        "Vendas (R$)": st.column_config.NumberColumn("Vendas (R$)",min_value=0.0,format="%.2f",required=True),
                        "Taxa (%)": st.column_config.NumberColumn("Taxa (%)",min_value=0.0,max_value=100.0,format="%.4f",required=True),
                    },
                )
                enviar = st.form_submit_button("💾 Salvar alterações", type="primary")
            if enviar:
                try:
                    salvar_taxas_cartoes(mes_ativo, editado.to_dict("records"))
                    st.session_state[chave_edicao] = False
                    st.success("Valores salvos com sucesso.")
                    st.rerun()
                except (ValueError, KeyError) as erro:
                    st.error(str(erro))
            if st.button("Cancelar edição", key=f"cancelar_financeiro_{mes_ativo}"):
                st.session_state[chave_edicao] = False
                st.rerun()
        st.divider()
        st.subheader("🏧 Mensalidade das máquinas")
        st.caption("Cadastre o aluguel ou mensalidade fixa de cada máquina. É uma despesa mensal, independente das taxas percentuais.")
        preparar_mensalidade_maquina()
        mensalidades = obter_mensalidades_maquinas(mes_ativo)
        chave_maq = f"editar_mensalidades_{mes_ativo}"
        if chave_maq not in st.session_state:
            st.session_state[chave_maq] = False
        if mensalidades:
            st.dataframe(pd.DataFrame(mensalidades), hide_index=True, use_container_width=True,
                         column_config={"Mensalidade (R$)": st.column_config.NumberColumn("Mensalidade (R$)", format="R$ %.2f")})
        else:
            st.info("Nenhuma mensalidade cadastrada para este mês.")
        st.metric("Total de mensalidades", f"R$ {formatar_numero_br(sum(r['Mensalidade (R$)'] for r in mensalidades))}")
        if not st.session_state[chave_maq]:
            if st.button("✏️ Alterar mensalidades" if mensalidades else "➕ Cadastrar mensalidade", key=f"abrir_maq_{mes_ativo}"):
                st.session_state[chave_maq] = True
                st.rerun()
        else:
            st.caption("Adicione uma linha para cada máquina. Para remover, exclua a linha e salve.")
            with st.form(f"form_mensalidades_{mes_ativo}"):
                edit_maq = st.data_editor(pd.DataFrame(mensalidades or [{"Operadora / Máquina": "", "Mensalidade (R$)": 0.0}]),
                    num_rows="dynamic", hide_index=True, use_container_width=True,
                    column_config={
                        "Operadora / Máquina": st.column_config.TextColumn("Operadora / Máquina", required=True),
                        "Mensalidade (R$)": st.column_config.NumberColumn("Mensalidade (R$)", min_value=0.0, format="%.2f", required=True),
                    })
                salvar_maq = st.form_submit_button("💾 Salvar mensalidades", type="primary")
            if salvar_maq:
                try:
                    salvar_mensalidades_maquinas(mes_ativo, edit_maq.to_dict("records"))
                    st.session_state[chave_maq] = False
                    st.rerun()
                except (ValueError, KeyError) as erro:
                    st.error(str(erro))
            if st.button("Cancelar edição de mensalidades", key=f"cancelar_maq_{mes_ativo}"):
                st.session_state[chave_maq] = False
                st.rerun()
        st.caption("A DRE considera somente as taxas como despesas, sem duplicar as vendas. Confira possíveis lançamentos manuais dessas mesmas taxas.")
    except Exception as e:
        st.error(f'Não foi possível acessar as taxas de cartões: {type(e).__name__}. Verifique permissões do banco.')

if menu.startswith("📊 DRE Spoleto") or menu in ("📈 Dashboard de Gráficos", "✍️ Ajustes Manuais da DRE"):
    eh_dashboard = menu == "📈 Dashboard de Gráficos"
    eh_editor = menu == "✍️ Ajustes Manuais da DRE"
    eh_dre = not eh_dashboard and not eh_editor
    if eh_dashboard:
        st.subheader(f"📈 Dashboard de Gráficos — {NOMES_MESES[mes_ativo]}")
    elif eh_editor:
        st.subheader(f"✍️ Ajustes Manuais da DRE — {NOMES_MESES[mes_ativo]}")
        st.caption("Edite os valores e clique em Salvar. As notas fiscais já lançadas são preservadas; o sistema grava somente a diferença como ajuste.")
    else:
        st.subheader(f"📊 Demonstrativo de Resultados (DRE) — {NOMES_MESES[mes_ativo]}")
        st.caption("Demonstrativo de consulta. Para alterar valores, use Ajustes Manuais da DRE; taxas de cartões são calculadas no módulo Financeiro.")

    df_l = obter_lancamentos_mes(mes_ativo)
    somas_escaneadas = df_l.groupby("detalhamento")["valor"].sum().to_dict() if not df_l.empty else {}
    # Indicadores de compras: independem do fechamento do inventário.
    # A classificação Horte possui detalhamento Alimentos, portanto não pode
    # ser somada uma segunda vez ao total de alimentos.
    categorias_compras = ("Demais Alimentos", "Pratos da Campanha", "Horte", "Bebidas", "Descartáveis")
    compras_por_categoria = (
        df_l[df_l["classificacao"].isin(categorias_compras)]
        .groupby("classificacao")["valor"].sum().to_dict()
        if not df_l.empty else {}
    )
    compras_alimentos = (float(compras_por_categoria.get("Demais Alimentos", 0))
                        + float(compras_por_categoria.get("Pratos da Campanha", 0)))
    compras_horte = float(compras_por_categoria.get("Horte", 0))
    compras_bebidas = float(compras_por_categoria.get("Bebidas", 0))
    compras_descartaveis = float(compras_por_categoria.get("Descartáveis", 0))
    total_compras_cmv = sum((compras_alimentos, compras_horte, compras_bebidas, compras_descartaveis))
    ajustes_banco = obter_ajustes_dre(mes_ativo)
    try:
        preparar_taxas_cartoes()
        taxas_cartoes_dre = totais_taxas_cartoes(mes_ativo)
    except Exception:
        st.error('Não foi possível carregar as taxas de cartões. Confira a conexão e as permissões no Supabase.')
        st.stop()
    adicionais_cartoes = {'Custo Cartão de Crédito': taxas_cartoes_dre.get('Crédito',0.0),
                          'Custo Cartão de Débito': taxas_cartoes_dre.get('Débito',0.0),
                          'Taxas Pix': taxas_cartoes_dre.get('Pix',0.0),
                          'Taxas Voucher': taxas_cartoes_dre.get('Voucher',0.0)}
    try:
        preparar_mensalidade_maquina()
        adicionais_cartoes['Mensalidade da Máquina'] = total_mensalidades_maquinas(mes_ativo)
    except Exception:
        st.error('Não foi possível consultar mensalidades das máquinas no Supabase.')
        st.stop()

    cmv_auto, aviso_cmv = apurar_cmv_automatico(mes_ativo)
    # Variação de inventário (Estoque inicial - Final), como na planilha modelo.
    # Positiva: consumiu estoque e aumenta o CMV. Negativa: estoque cresceu e reduz o CMV.
    # Sem inventário fechado não há variação apurada: entra como zero.
    variacao_estoque = (round(cmv_auto["Estoque Inicial"] - cmv_auto["Estoque Final"], 2)
                        if cmv_auto is not None else 0.0)
    if aviso_cmv:
        st.info("📦 Inventário ainda não fechado: " + aviso_cmv + " Até lá, a variação de inventário aparece zerada na DRE e o CMV usa só as compras e os fretes.")
    else:
        st.success("📦 Inventário fechado: a variação (estoque inicial − final) já está somada ao subtotal CMV da DRE.")
        if cmv_auto["CMV Consolidado"] < 0:
            st.warning("Há CMV negativo. Confira compras, quantidades e custos antes de utilizar a DRE.")

    CONTAS_DRE_PAINEL = [
        ("Faturamento Balcão", None, 0.0),
        ("Faturamento Delivery", None, 0.0),
        ("Imposto Federal", "Imposto Federal", 0.0),
        ("Imposto Estadual", "Imposto Estadual", 0.0),
        ("CMV Consolidado", None, 0.0),
        ("Fretes", "Fretes", 0.0),
        ("Aluguel", "Aluguel", 0.0),
        ("Ar condicionado", "Ar Condicionado", 0.0),
        ("Condomínio", "Condomínio", 0.0),
        ("Fundo de Promoção", "Fundo De Promoção", 0.0),
        ("IPTU", "Iptu", 0.0),
        ("Taxas e Outros", "Taxas E Outros", 0.0),
        ("Salário", "Salário", 0.0),
        ("Adiantamento", "Adiantamento", 0.0),
        ("Vale Transporte", "Vale Transporte", 0.0),
        ("Diárias", "Diárias", 0.0),
        ("Farmácia", "Farmácia", 0.0),
        ("Benefícios (Alimentação Funcionários)", "Benefícios", 0.0),
        ("Encargos", "Encargos", 0.0),
        ("FGTS", "FGTS", 0.0),
        ("Férias", "Férias", 0.0),
        ("13 salário", "13 Salário", 0.0),
        ("Provisões", "Provisões", 0.0),
        ("Rescisão", "Rescisão", 0.0),
        ("Outros (pessoal)", "Outros (pessoal)", 0.0),
        ("Água e Esgoto", "Água E Esgoto", 0.0),
        ("Energia Elétrica", "Energia Elétrica", 0.0),
        ("Gás", "Gás", 0.0),
        ("Internet", "Internet", 0.0),
        ("Telefone", "Telefone", 0.0),
        ("Outros (utilidades)", "Outros (utilidades)", 0.0),
        ("Serviços", "Serviços", 0.0),
        ("Terceiros", "Terceiros", 0.0),
        ("Gcom", "Gcom", 0.0),
        ("Contador", "Contador", 0.0),
        ("Material de Escritório", "Material De Escritório", 0.0),
        ("Material de Limpeza", "Material De Limpeza", 0.0),
        ("Uniformes", "Uniformes", 0.0),
        ("Utensílios", "Utensílios", 0.0),
        ("Outros Materiais de Uso e Consumo", "Outros Materiais De Uso E Consumo", 0.0),
        ("Serviço - Manutenção e Reparos", "Serviço - Manutenção E Reparos", 0.0),
        ("Material - Manutenção e Reparos", "Material - Manutenção E Reparos", 0.0),
        ("Taxa de entrega arrecadada", None, 0.0),  # Chave histórica: taxa paga ao iFood
        ("Comissão agregadores", "Comissão Agregadores", 0.0),
        ("Comissão iFood", "Comissão iFood", 0.0),
        ("Mensalidade iFood", "Mensalidade iFood", 0.0),
        ("Promoções iFood", "Promoções iFood", 0.0),
        ("Custo com entrega (motoqueiros)", "Custo Com Entrega (Motoqueiros)", 0.0),
        ("Anúncios/Propagandas", "Anúncios/Propagandas", 0.0),
        ("Fundo de Marketing", "Fundo De Marketing", 0.0),
        ("Royalties", "Royalties", 0.0),
        ("Custo Cartão de Crédito", "Custo Cartão De Crédito", 0.0),
        ("Custo Cartão de Débito", "Custo Cartão De Débito", 0.0),
        ("Taxas Pix", "Taxas Pix", 0.0),
        ("Taxas Voucher", "Taxas Voucher", 0.0),
        ("Mensalidade da Máquina", "Mensalidade da Máquina", 0.0),
        ("Total Bonificação", None, 0.0),
        ("Carro da Loja", "Carro da Loja", 0.0),
        ('Despesas de Viagens', 'Viagens', 0.0),
        ('Despesas de Convenção', 'Convenção', 0.0),
        ('Rateio de Escritório Administrativo', 'Rateio de Escritório Administrativo', 0.0),
        ('Pessoal - Supervisor e Nutricionista', 'Pessoal - Supervisor e Nutricionista', 0.0),
        ('Empréstimos Bancário', 'Empréstimos Bancário', 0.0),
        ('Pronampe', 'Pronampe', 0.0),
        ('Juros de Empréstimos', 'Juros de Empréstimos', 0.0),
        ('Empréstimo Folha de Pagamento', 'Empréstimo Folha de Pagamento', 0.0),
        ('Capex', 'Capex', 0.0),
        ('Pro Labore', 'Pro Labore', 0.0),

    ]

    lista_linhas_editaveis = []
    for nome_conta, chave_det, val_padrao in CONTAS_DRE_PAINEL:
        val_escaneado = float(somas_escaneadas.get(chave_det, 0.0)) if chave_det else 0.0
        val_ajuste = float(ajustes_banco.get(nome_conta, val_padrao))
        val_final = (cmv_auto[nome_conta] if cmv_auto is not None and nome_conta in CONTAS_CMV
                     else (0.0 if nome_conta in CONTAS_CMV else val_escaneado + val_ajuste))
        lista_linhas_editaveis.append({"CONTA": nome_conta, "VALOR (R$)": formatar_numero_br(round(val_final + adicionais_cartoes.get(nome_conta,0.0), 2))})

    df_base_editavel = pd.DataFrame(lista_linhas_editaveis)
    if eh_editor:
        st.write("**Informe os valores no padrão brasileiro (ex.: 1.234,56).**")
        qtd_lanc = len(df_l)
        df_dre_editado = st.data_editor(
            df_base_editavel,
            column_config={
                "CONTA": st.column_config.TextColumn("Conta / Indicador", disabled=True),
                "VALOR (R$)": st.column_config.TextColumn("VALOR (R$) — padrão 1.234,56", help="O CMV é automático após fechamento; demais valores podem ser editados."),
            },
            use_container_width=True,
            num_rows="fixed",
            height=520,
            key=f"editor_dre_{mes_ativo}_v{qtd_lanc}",
        )

        # Reservamos o espaço da própria tabela DRE logo após o editor. O conteúdo
        # é calculado mais abaixo, mas renderizado aqui em cada rerun do Streamlit.
        painel_dre_atualizado = st.empty()

        # Resumo reativo: o Streamlit recalcula quando a edição de uma célula é
        # confirmada (Enter ou clique fora). Não é necessário clicar em Salvar.
        valores_ao_vivo = {
            str(linha["CONTA"]): converter_numero_br(linha["VALOR (R$)"])
            for _, linha in df_dre_editado.iterrows()
        }
        def valor_ao_vivo(nome):
            return float(valores_ao_vivo.get(nome, 0.0) or 0.0)

        grupos_operacionais_ao_vivo = {
            "Impostos": ["Imposto Federal", "Imposto Estadual"],
            "Ocupação": ["Aluguel", "Ar condicionado", "Condomínio", "Fundo de Promoção", "IPTU", "Taxas e Outros"],
            "Pessoal": ["Salário", "Adiantamento", "Vale Transporte", "Farmácia", "Diárias", "Benefícios (Alimentação Funcionários)", "Encargos", "FGTS", "Férias", "13 salário", "Provisões", "Rescisão", "Outros (pessoal)"],
            "Utilidades": ["Água e Esgoto", "Energia Elétrica", "Gás", "Internet", "Telefone", "Outros (utilidades)"],
            "Serviços": ["Serviços", "Terceiros", "Gcom", "Contador"],
            "Materiais de uso e consumo": ["Material de Escritório", "Material de Limpeza", "Uniformes", "Utensílios", "Outros Materiais de Uso e Consumo"],
            "Manutenção": ["Serviço - Manutenção e Reparos", "Material - Manutenção e Reparos"],
            "Delivery": ["Comissão agregadores", "Comissão iFood", "Mensalidade iFood", "Promoções iFood", "Custo com entrega (motoqueiros)"],
            "Marketing e franqueador": ["Anúncios/Propagandas", "Fundo de Marketing", "Royalties"],
            "Financeiro": ["Custo Cartão de Crédito", "Custo Cartão de Débito", "Taxas Pix", "Taxas Voucher", "Mensalidade da Máquina"],
        }
        subtotais_ao_vivo = {
            grupo: sum(valor_ao_vivo(conta) for conta in contas)
            for grupo, contas in grupos_operacionais_ao_vivo.items()
        }
        subtotais_ao_vivo["Delivery"] = subtotais_ao_vivo["Delivery"] + abs(valor_ao_vivo("Taxa de entrega arrecadada"))
        subtotais_ao_vivo["Estoque/CMV e fretes"] = (
            total_compras_cmv + variacao_estoque
        ) + valor_ao_vivo("Fretes")
        total_operacional_ao_vivo = sum(subtotais_ao_vivo.values())
        contas_nao_operacionais_ao_vivo = [
            "Carro da Loja", "Despesas de Viagens", "Despesas de Convenção",
            "Rateio de Escritório Administrativo", "Pessoal - Supervisor e Nutricionista",
            "Empréstimos Bancário", "Pronampe", "Juros de Empréstimos",
            "Empréstimo Folha de Pagamento", "Capex", "Pro Labore",
        ]
        total_nao_operacional_ao_vivo = sum(
            valor_ao_vivo(conta) for conta in contas_nao_operacionais_ao_vivo
        )
        st.info(
            "A tabela DRE completa, logo abaixo, atualiza os subtotais e resultados "
            "quando você confirma uma célula. As alterações só são gravadas ao clicar em Salvar."
        )

        col_save_dre, _ = st.columns([2, 3])
        with col_save_dre:
            if st.button("💾 Salvar Lançamentos e Ajustes do DRE na Base de Dados", type="primary", use_container_width=True):
                novos_ajustes = {}
                for conta, valor in zip(df_dre_editado["CONTA"], df_dre_editado["VALOR (R$)"]):
                    conta = str(conta)
                    if conta == "CMV Consolidado":
                        continue  # CMV apurado não é ajuste manual.
                    base_nota = float(somas_escaneadas.get(next((det for nome, det, _ in CONTAS_DRE_PAINEL if nome == conta), None), 0.0))
                    novos_ajustes[conta] = converter_numero_br(valor) - base_nota - adicionais_cartoes.get(conta,0.0)
                salvar_ajustes_dre(mes_ativo, novos_ajustes)
                st.success("✅ Valores gravados com sucesso!")
                st.rerun()

    df_valores_calculo = df_dre_editado if eh_editor else df_base_editavel
    v_map = {str(conta): converter_numero_br(valor) for conta, valor in zip(df_valores_calculo["CONTA"], df_valores_calculo["VALOR (R$)"])}
    if cmv_auto is not None:
        v_map.update(cmv_auto)  # A DRE nunca usa edição manual no lugar do CMV fechado.


    def v(k):
        return float(v_map.get(k, 0.0) or 0.0)

    fat_balcao = v("Faturamento Balcão")
    fat_delivery = v("Faturamento Delivery")
    venda_bruta = fat_balcao + fat_delivery
    imp_fed = v("Imposto Federal")
    imp_est = v("Imposto Estadual")
    rec_liquida = venda_bruta - (imp_fed + imp_est)

    cmv_consolidado = cmv_auto["CMV Consolidado"] if cmv_auto else 0.0
    cmv_fret = v("Fretes")
    # Enquanto o inventário não estiver fechado, as compras são uma
    # aproximação gerencial do CMV; não apresentamos lucro bruto inflado.
    cmv_para_resultado = total_compras_cmv + variacao_estoque  # compras + variação de inventário, sem frete
    total_cmv = cmv_para_resultado + cmv_fret
    lucro_bruto = rec_liquida - total_cmv

    total_ocup = v("Aluguel") + v("Ar condicionado") + v("Condomínio") + v("Fundo de Promoção") + v("IPTU") + v("Taxas e Outros")
    total_pess = (
        v("Salário") + v("Adiantamento") + v("Vale Transporte") + v("Farmácia") + v("Diárias") + v("Benefícios (Alimentação Funcionários)") +
        v("Encargos") + v("FGTS") + v("Férias") + v("13 salário") + v("Provisões") + v("Rescisão") + v("Outros (pessoal)")
    )
    total_util = v("Água e Esgoto") + v("Energia Elétrica") + v("Gás") + v("Internet") + v("Telefone") + v("Outros (utilidades)")
    total_serv = v("Serviços") + v("Terceiros") + v("Gcom") + v("Contador")
    total_mat = (
        v("Material de Escritório") + v("Material de Limpeza") + v("Uniformes") +
        v("Utensílios") + v("Outros Materiais de Uso e Consumo")
    )
    total_manut = v("Serviço - Manutenção e Reparos") + v("Material - Manutenção e Reparos")
    # A conta histórica "Taxa de entrega arrecadada" representa TAXA PAGA AO IFOOD,
    # e não despesa com motoqueiros nem receita de entrega.
    # Mantemos a chave histórica no Supabase, sem migrar ou duplicar lançamentos.
    # A taxa é positiva na DRE e somada UMA ÚNICA VEZ ao grupo Delivery.
    taxa_plataforma_ifood = abs(v("Taxa de entrega arrecadada"))
    despesa_entregas = taxa_plataforma_ifood  # Alias de compatibilidade com a auditoria existente
    total_deliv = (v("Comissão agregadores") + v("Comissão iFood") +
                   v("Mensalidade iFood") + v("Promoções iFood") +
                   v("Custo com entrega (motoqueiros)") + despesa_entregas)
    total_mkt = v("Anúncios/Propagandas") + v("Fundo de Marketing") + v("Royalties")
    total_fin = v("Custo Cartão de Crédito") + v("Custo Cartão de Débito") + v("Taxas Pix") + v("Taxas Voucher") + v("Mensalidade da Máquina")
    # Gestão provisória: antes do fechamento do inventário, usar as compras
    # como referência TEMPORÁRIA de gasto operacional. Após o fechamento,
    # substituir pelas informações de CMV consolidado, sem duplicar compras.
    compras_provisorias = total_compras_cmv
    custo_estoque_para_despesas = cmv_para_resultado  # mesmo CMV do lucro bruto
    grupos_operacionais = {
        "Impostos": imp_fed + imp_est,
        "Total CMV (com frete)": custo_estoque_para_despesas + cmv_fret,
        "Ocupação": total_ocup,
        "Pessoal (inclui FGTS)": total_pess,
        "Utilidades": total_util,
        "Serviços (inclui Gcom e Contador)": total_serv,
        "Materiais de uso e consumo": total_mat,
        "Manutenção": total_manut,
        "Delivery": total_deliv,
        "Marketing e franqueador": total_mkt,
        "Financeiro": total_fin,
    }
    total_despesas_operacionais = sum(grupos_operacionais.values())
    # Regra financeira: a despesa paga de entrega entra no TOTAL OPERACIONAL
    # e reduz os dois resultados (gerencial e final), exatamente uma vez.
    # Não usar o valor com sinal negativo como receita/abatimento de custo.
    despesas_operacionais_sem_entregas = total_despesas_operacionais - despesa_entregas
    total_despesas_operacionais = despesas_operacionais_sem_entregas + despesa_entregas
    res_operacional = venda_bruta - total_despesas_operacionais
    bonificacao = v("Total Bonificação")
    resultado_final_operacional = res_operacional + bonificacao

    total_viagens = v("Despesas de Viagens") + v("Despesas de Convenção")
    total_administrativas = (
        v("Rateio de Escritório Administrativo") +
        v("Pessoal - Supervisor e Nutricionista")
    )
    total_emprestimos = (
        v("Empréstimos Bancário") + v("Pronampe") +
        v("Juros de Empréstimos") + v("Empréstimo Folha de Pagamento")
    )
    total_investimentos = v("Capex")
    total_pro_labore = v("Pro Labore")
    despesas_nao_operacionais = (
        v("Carro da Loja") + total_viagens + total_administrativas +
        total_emprestimos + total_investimentos + total_pro_labore
    )
    grupos_nao_operacionais = {
        "Viagens": total_viagens,
        "Despesas administrativas": total_administrativas,
        "Empréstimos": total_emprestimos,
        "Investimentos": total_investimentos,
        "Pró-labore": total_pro_labore,
        "Carro da Loja": v("Carro da Loja"),
    }
    despesas_nao_operacionais = sum(grupos_nao_operacionais.values())
    total_geral_despesas = total_despesas_operacionais + despesas_nao_operacionais
    res_final = resultado_final_operacional - despesas_nao_operacionais
    # Auditoria independente: conferir que a entrega realmente reduziu o lucro.
    resultado_sem_despesa_entregas = (venda_bruta - despesas_operacionais_sem_entregas
                                    + bonificacao - despesas_nao_operacionais)
    if abs((resultado_sem_despesa_entregas - res_final) - despesa_entregas) > 0.011:
        st.error("Inconsistência: despesa de entrega não foi abatida corretamente do resultado final.")
        st.stop()
    # Conferência: não forçar o percentual de referência do consultor.
    # A diferença remanescente depende dos lançamentos reais, inclusive royalties.

    def pct(val):
        return f"{(val / venda_bruta) * 100:.2f}%" if venda_bruta > 0 else "0.00%"

    if eh_dre:
        st.markdown("---")
        st.write("### 📈 Visão Consolidada em Tempo Real")
        # Cartões responsivos da visão consolidada, sem truncar valores.
        st.markdown("""
        <style>
        .capry-resumo-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:14px;margin:14px 0 18px;}
        .capry-resumo-card {min-width:0;border:1px solid #dbe5f2;background:#f8faff;border-radius:16px;
          padding:18px;box-shadow:0 3px 12px rgba(13,39,77,.05);}
        .capry-resumo-card .titulo {font-size:13px;font-weight:650;color:#526581;margin-bottom:10px;}
        .capry-resumo-card .valor {font-size:clamp(19px,1.8vw,27px);font-weight:750;color:#102b51;
          overflow-wrap:anywhere;line-height:1.25;font-variant-numeric:tabular-nums;}
        .capry-resumo-card .indicador {display:inline-block;margin-top:10px;padding:4px 9px;
          border-radius:100px;background:#e4edf9;color:#194679;font-size:12px;font-weight:650;}
        .capry-resumo-card.destaque {background:linear-gradient(130deg,#102b51,#1e4a83);border-color:#204b82;}
        .capry-resumo-card.destaque .titulo {color:#d8e7fa;}
        .capry-resumo-card.destaque .valor {color:white;}
        .capry-resumo-card.destaque .indicador {background:#ffffff20;color:#fff;}
        @media(max-width:640px){.capry-resumo-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;}
          .capry-resumo-card{padding:13px 11px;}.capry-resumo-card .valor{font-size:18px;}}
        @media(max-width:380px){.capry-resumo-grid{grid-template-columns:1fr;}}
        </style>
        """, unsafe_allow_html=True)
        resumo_cards = [
            ("Venda Bruta", venda_bruta, None, False),
            ("Total CMV com frete", total_cmv, pct(total_cmv) + " da venda", False),
            ("Lucro Bruto", lucro_bruto, pct(lucro_bruto) + " da venda", False),
            ("Resultado Final", res_final, pct(res_final) + " da venda", True),
            ("Horte (incluído no CMV)", compras_horte, None, False),
        ]
        html_resumo = '<div class="capry-resumo-grid">'
        for titulo, valor, indicador, destaque in resumo_cards:
            classe = ' destaque' if destaque else ''
            html_resumo += (f'<div class="capry-resumo-card{classe}">'
                           f'<div class="titulo">{titulo}</div>'
                           f'<div class="valor">R$ {formatar_numero_br(valor)}</div>')
            if indicador:
                html_resumo += f'<div class="indicador">{indicador}</div>'
            html_resumo += '</div>'
        html_resumo += '</div>'
        st.markdown(html_resumo, unsafe_allow_html=True)
        st.caption("Critério gerencial escolhido: CMV sem frete = Alimentos (sem Horte) + Horte + Bebidas + Descartáveis + variação de inventário (estoque inicial − final); CMV com frete = subtotal + fretes.")
        st.markdown("#### 🧾 Compras do mês para composição do CMV")
        # Cartões responsivos: números completos, sem truncamento do st.metric.
        st.markdown("""
        <style>
        .capry-compras-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:14px;margin:12px 0 20px;}
        .capry-compra-card {min-width:0;background:#f8faff;border:1px solid #dbe5f2;border-radius:16px;
          padding:17px 18px;box-shadow:0 3px 12px rgba(13,39,77,.05);}
        .capry-compra-card .titulo {font-size:13px;font-weight:650;color:#526581;margin-bottom:10px;}
        .capry-compra-card .valor {font-size:clamp(17px,1.65vw,24px);font-weight:750;color:#102b51;
          overflow-wrap:anywhere;font-variant-numeric:tabular-nums;line-height:1.25;}
        .capry-compra-card.total {background:linear-gradient(130deg,#102b51,#1e4a83);border-color:#204b82;}
        .capry-compra-card.total .titulo {color:#d8e7fa;}
        .capry-compra-card.total .valor {color:#fff;}
        @media(max-width:640px){.capry-compras-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;}
          .capry-compra-card{padding:13px 11px;}.capry-compra-card .valor{font-size:17px;}}
        </style>
        """, unsafe_allow_html=True)
        valores_compras = [
            ("Alimentos", compras_alimentos), ("Horte", compras_horte),
            ("Bebidas", compras_bebidas), ("Descartáveis", compras_descartaveis),
            ("Total de compras", total_compras_cmv),
        ]
        html_compras = '<div class="capry-compras-grid">'
        for titulo, valor in valores_compras:
            classe = ' total' if titulo == 'Total de compras' else ''
            html_compras += (f'<div class="capry-compra-card{classe}">'
                             f'<div class="titulo">{titulo}</div>'
                             f'<div class="valor">R$ {formatar_numero_br(valor)}</div></div>')
        html_compras += '</div>'
        st.markdown(html_compras, unsafe_allow_html=True)
        if cmv_auto is None:
            st.warning("Resultado e lucro bruto provisórios: usamos compras + fretes como estimativa do CMV até fechar o inventário. Compras não são necessariamente iguais ao custo das mercadorias vendidas.")

    if eh_dashboard:
        # Dashboard com gráficos de rosca (Plotly), mantendo dados da DRE.
        st.markdown("### 📊 Dashboard financeiro")
        st.caption(f"Distribuição dos valores de {NOMES_MESES[mes_ativo]} — dados da DRE selecionada.")
        try:
            import plotly.graph_objects as go
        except ImportError:
            st.warning("Para exibir os gráficos de rosca, adicione `plotly` ao requirements.txt e publique novamente.")
        else:
            CORES = ["#2563eb", "#06b6d4", "#8b5cf6", "#f59e0b", "#10b981",
                     "#ef4444", "#6366f1", "#14b8a6", "#f97316", "#a855f7",
                     "#64748b", "#84cc16", "#ec4899"]

            def rosca(titulo, dados, chave="valor", centro="Total", altura=370):
                positivos = [(str(nome), float(valor)) for nome, valor in dados.items()
                             if valor is not None and float(valor) > 0]
                st.markdown(f"**{titulo}**")
                if not positivos:
                    st.info("Sem valores positivos para este gráfico no mês selecionado.")
                    return
                nomes, valores = zip(*positivos)
                total = sum(valores)
                fig = go.Figure(go.Pie(
                    labels=nomes, values=valores, hole=0.67,
                    marker=dict(colors=CORES[:len(nomes)], line=dict(color="#ffffff", width=2)),
                    textinfo="percent", textposition="inside",
                    hovertemplate="%{label}<extra></extra><br>R$ %{value:,.2f} (%{percent})",
                    sort=False,
                ))
                fig.add_annotation(x=0.5, y=0.54, text=centro, showarrow=False,
                                   font=dict(size=13, color="#64748b"))
                fig.add_annotation(x=0.5, y=0.45,
                                   text=f"R$ {formatar_numero_br(total)}",
                                   showarrow=False, font=dict(size=19, color="#0f172a"))
                fig.update_layout(height=altura, margin=dict(l=5, r=5, t=15, b=10),
                                  paper_bgcolor="rgba(0,0,0,0)",
                                  font=dict(size=12), showlegend=True,
                                  legend=dict(orientation="h", y=-0.12, x=0.5, xanchor="center"))
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

            col_g1, col_g2 = st.columns(2, gap="large")
            with col_g1:
                rosca("💳 Para onde vai o dinheiro — despesas operacionais",
                      grupos_operacionais, centro="Despesas")
            with col_g2:
                contas_pessoal_grafico = [
                    "Salário", "Adiantamento", "Vale Transporte", "Farmácia",
                    "Benefícios (Alimentação Funcionários)", "Encargos", "FGTS",
                    "Férias", "13 salário", "Provisões", "Rescisão", "Diárias",
                    "Outros (pessoal)",
                ]
                rosca("👥 Composição das despesas de Pessoal",
                      {nome: v(nome) for nome in contas_pessoal_grafico}, centro="Pessoal")

            col_g3, col_g4 = st.columns(2, gap="large")
            with col_g3:
                rosca("🏢 Despesas não operacionais", grupos_nao_operacionais,
                      centro="Não operacional")
            with col_g4:
                rosca("🧾 Compras por tipo",
                      {"Alimentos (sem Horte)": compras_alimentos,
                       "Horte": compras_horte, "Bebidas": compras_bebidas,
                       "Descartáveis": compras_descartaveis}, centro="Compras")

            st.markdown("#### 📈 Indicadores do mês")
            ind1, ind2, ind3 = st.columns(3)
            ind1.metric("Venda bruta", f"R$ {formatar_numero_br(venda_bruta)}")
            ind2.metric("Despesas totais", f"R$ {formatar_numero_br(total_geral_despesas)}")
            ind3.metric("Resultado final", f"R$ {formatar_numero_br(res_final)}")
            st.caption("Os gráficos de rosca mostram apenas valores positivos. O resultado final pode ser negativo e aparece no indicador, não como fatia da rosca.")

    if eh_dre:
        with st.expander("🔎 Memória de cálculo do CMV — compras e estoques", expanded=False):
            st.caption("Valores informativos: NÃO são somados novamente ao resultado. O total CMV com frete já inclui os fretes uma única vez.")
            st.dataframe(pd.DataFrame([
                {"Componente": "Alimentos (sem Horte)", "Valor (R$)": compras_alimentos},
                {"Componente": "Compras de Horte", "Valor (R$)": compras_horte},
                {"Componente": "Compras de bebidas", "Valor (R$)": compras_bebidas},
                {"Componente": "Compras de descartáveis", "Valor (R$)": compras_descartaveis},
                {"Componente": "Total de compras elegíveis", "Valor (R$)": total_compras_cmv},
                {"Componente": "Estoque inicial", "Valor (R$)": cmv_auto["Estoque Inicial"] if cmv_auto else None},
                {"Componente": "Estoque final", "Valor (R$)": cmv_auto["Estoque Final"] if cmv_auto else None},
                {"Componente": "Variação de inventário (inicial − final)", "Valor (R$)": variacao_estoque if cmv_auto else None},
                {"Componente": "Subtotal CMV sem frete (compras + variação)", "Valor (R$)": cmv_para_resultado},
                {"Componente": "Fretes e carretos", "Valor (R$)": cmv_fret},
                {"Componente": "Total CMV com frete", "Valor (R$)": total_cmv},
            ]), hide_index=True, use_container_width=True)
            st.caption("Subtotal CMV = compras das quatro categorias + estoque inicial − estoque final. A variação só entra depois que o inventário do mês é fechado.")

        estrutura_dre_spoleto = [
            {"CONTA": "🔹 VENDA BRUTA", "VALOR": venda_bruta, "%": "100.00%"},
            {"CONTA": "  • Faturamento Balcão", "VALOR": fat_balcao, "%": pct(fat_balcao)},
            {"CONTA": "  • Faturamento Delivery", "VALOR": fat_delivery, "%": pct(fat_delivery)},
            {"CONTA": "(-) Imposto Federal", "VALOR": imp_fed, "%": pct(imp_fed)},
            {"CONTA": "(-) Imposto Estadual", "VALOR": imp_est, "%": pct(imp_est)},
            {"CONTA": "∑ SUBTOTAL IMPOSTOS", "VALOR": imp_fed + imp_est, "%": pct(imp_fed + imp_est)},
            {"CONTA": "🔹 RECEITA LÍQUIDA", "VALOR": rec_liquida, "%": pct(rec_liquida)},
            {"CONTA": "----------------------------------------", "VALOR": None, "%": ""},
            # Horte aparece separado de Alimentos. As quatro compras e a variação
            # de inventário já compõem o subtotal CMV: não somar novamente.
            {"CONTA": "  • Alimentos (sem Horte)", "VALOR": compras_alimentos, "%": pct(compras_alimentos)},
            {"CONTA": "  • Horte", "VALOR": compras_horte, "%": pct(compras_horte)},
            {"CONTA": "  • Bebidas", "VALOR": compras_bebidas, "%": pct(compras_bebidas)},
            {"CONTA": "  • Descartáveis", "VALOR": compras_descartaveis, "%": pct(compras_descartaveis)},
            {"CONTA": ("  • Variação de inventário (Estoque inicial - Final)" if cmv_auto is not None
                       else "  • Variação de inventário (Estoque inicial - Final) — inventário não fechado"),
             "VALOR": variacao_estoque, "%": pct(variacao_estoque)},
            # Modelo da planilha: subtotal sem frete + frete = CMV total.
            # As linhas informativas acima NÃO entram novamente no somatório.
            {"CONTA": "📦 SUBTOTAL CMV (SEM FRETE)",
             "VALOR": cmv_para_resultado, "%": pct(cmv_para_resultado)},
            {"CONTA": "  • Fretes e carretos (CMV)", "VALOR": cmv_fret, "%": pct(cmv_fret)},
            {"CONTA": "📦 TOTAL CMV (COM FRETE)",
             "VALOR": total_cmv, "%": pct(total_cmv)},
            {"CONTA": "🔹 LUCRO BRUTO", "VALOR": lucro_bruto, "%": pct(lucro_bruto)},
            {"CONTA": "----------------------------------------", "VALOR": None, "%": ""},
            {"CONTA": "🏢 TOTAL OCUPAÇÃO", "VALOR": total_ocup, "%": pct(total_ocup)},
            {"CONTA": "  • Aluguel", "VALOR": v("Aluguel"), "%": pct(v("Aluguel"))},
            {"CONTA": "  • Ar condicionado", "VALOR": v("Ar condicionado"), "%": pct(v("Ar condicionado"))},
            {"CONTA": "  • Condomínio", "VALOR": v("Condomínio"), "%": pct(v("Condomínio"))},
            {"CONTA": "  • Fundo de Promoção", "VALOR": v("Fundo de Promoção"), "%": pct(v("Fundo de Promoção"))},
            {"CONTA": "  • IPTU", "VALOR": v("IPTU"), "%": pct(v("IPTU"))},
            {"CONTA": "  • Taxas e Outros", "VALOR": v("Taxas e Outros"), "%": pct(v("Taxas e Outros"))},
            {"CONTA": "👥 TOTAL PESSOAL", "VALOR": total_pess, "%": pct(total_pess)},
            {"CONTA": "  • Salário", "VALOR": v("Salário"), "%": pct(v("Salário"))},
            {"CONTA": "  • Adiantamento", "VALOR": v("Adiantamento"), "%": pct(v("Adiantamento"))},
            {"CONTA": "  • Vale Transporte", "VALOR": v("Vale Transporte"), "%": pct(v("Vale Transporte"))},
            {"CONTA": "  • Farmácia", "VALOR": v("Farmácia"), "%": pct(v("Farmácia"))},
            {"CONTA": "  • Benefícios (Alimentação Funcionários)", "VALOR": v("Benefícios (Alimentação Funcionários)"), "%": pct(v("Benefícios (Alimentação Funcionários)"))},
            {"CONTA": "  • Encargos", "VALOR": v("Encargos"), "%": pct(v("Encargos"))},
            {"CONTA": "  • FGTS", "VALOR": v("FGTS"), "%": pct(v("FGTS"))},
            {"CONTA": "  • Férias", "VALOR": v("Férias"), "%": pct(v("Férias"))},
            {"CONTA": "  • 13 salário", "VALOR": v("13 salário"), "%": pct(v("13 salário"))},
            {"CONTA": "  • Provisões", "VALOR": v("Provisões"), "%": pct(v("Provisões"))},
            {"CONTA": "  • Rescisão", "VALOR": v("Rescisão"), "%": pct(v("Rescisão"))},
            {"CONTA": "  • Diárias", "VALOR": v("Diárias"), "%": pct(v("Diárias"))},
            {"CONTA": "  • Outros (pessoal)", "VALOR": v("Outros (pessoal)"), "%": pct(v("Outros (pessoal)"))},
            {"CONTA": "🧾 TOTAL SERVIÇOS", "VALOR": total_serv, "%": pct(total_serv)},
            {"CONTA": "  • Serviços", "VALOR": v("Serviços"), "%": pct(v("Serviços"))},
            {"CONTA": "  • Terceiros", "VALOR": v("Terceiros"), "%": pct(v("Terceiros"))},
            {"CONTA": "  • Gcom", "VALOR": v("Gcom"), "%": pct(v("Gcom"))},
            {"CONTA": "  • Contador", "VALOR": v("Contador"), "%": pct(v("Contador"))},
            {"CONTA": "💡 TOTAL UTILIDADES", "VALOR": total_util, "%": pct(total_util)},
            {"CONTA": "  • Água e Esgoto", "VALOR": v("Água e Esgoto"), "%": pct(v("Água e Esgoto"))},
            {"CONTA": "  • Internet", "VALOR": v("Internet"), "%": pct(v("Internet"))},
            {"CONTA": "  • Telefone", "VALOR": v("Telefone"), "%": pct(v("Telefone"))},
            {"CONTA": "  • Outros (utilidades)", "VALOR": v("Outros (utilidades)"), "%": pct(v("Outros (utilidades)"))},
            {"CONTA": "  • Gás", "VALOR": v("Gás"), "%": pct(v("Gás"))},
            {"CONTA": "  • Energia Elétrica", "VALOR": v("Energia Elétrica"), "%": pct(v("Energia Elétrica"))},
            {"CONTA": "🧹 MATERIAIS DE USO & CONSUMO", "VALOR": total_mat, "%": pct(total_mat)},
            {"CONTA": "  • Material de Escritório", "VALOR": v("Material de Escritório"), "%": pct(v("Material de Escritório"))},
            {"CONTA": "  • Outros Materiais de Uso e Consumo", "VALOR": v("Outros Materiais de Uso e Consumo"), "%": pct(v("Outros Materiais de Uso e Consumo"))},
            {"CONTA": "  • Limpeza", "VALOR": v("Material de Limpeza"), "%": pct(v("Material de Limpeza"))},
            {"CONTA": "  • Utensílios", "VALOR": v("Utensílios"), "%": pct(v("Utensílios"))},
            {"CONTA": "  • Uniformes", "VALOR": v("Uniformes"), "%": pct(v("Uniformes"))},
            {"CONTA": "🔧 MANUTENÇÃO", "VALOR": total_manut, "%": pct(total_manut)},
            {"CONTA": "  • Serviço - Manutenção e Reparos", "VALOR": v("Serviço - Manutenção e Reparos"), "%": pct(v("Serviço - Manutenção e Reparos"))},
            {"CONTA": "  • Material - Manutenção e Reparos", "VALOR": v("Material - Manutenção e Reparos"), "%": pct(v("Material - Manutenção e Reparos"))},
            {"CONTA": "🛵 DELIVERY", "VALOR": total_deliv, "%": pct(total_deliv)},
            {"CONTA": "  • Comissão iFood", "VALOR": v("Comissão iFood"), "%": pct(v("Comissão iFood"))},
            {"CONTA": "  • Mensalidade iFood", "VALOR": v("Mensalidade iFood"), "%": pct(v("Mensalidade iFood"))},
            {"CONTA": "  • Promoções iFood", "VALOR": v("Promoções iFood"), "%": pct(v("Promoções iFood"))},
            {"CONTA": "  • Comissão agregadores", "VALOR": v("Comissão agregadores"), "%": pct(v("Comissão agregadores"))},
            {"CONTA": "  • Custo com entrega (motoqueiros)", "VALOR": v("Custo com entrega (motoqueiros)"), "%": pct(v("Custo com entrega (motoqueiros)"))},
            {"CONTA": "  • Taxa da plataforma iFood", "VALOR": despesa_entregas, "%": pct(despesa_entregas)},
            {"CONTA": "📢 MARKETING & FRANQUEADOR", "VALOR": total_mkt, "%": pct(total_mkt)},
            {"CONTA": "  • Anúncios/Propagandas", "VALOR": v("Anúncios/Propagandas"), "%": pct(v("Anúncios/Propagandas"))},
            {"CONTA": "  • Fundo de Marketing", "VALOR": v("Fundo de Marketing"), "%": pct(v("Fundo de Marketing"))},
            {"CONTA": "  • Royalties", "VALOR": v("Royalties"), "%": pct(v("Royalties"))},
            {"CONTA": "💳 CUSTO FINANCEIRO", "VALOR": total_fin, "%": pct(total_fin)},
            {"CONTA": "  • Custo Cartão de Crédito", "VALOR": v("Custo Cartão de Crédito"), "%": pct(v("Custo Cartão de Crédito"))},
            {"CONTA": "  • Custo Cartão de Débito", "VALOR": v("Custo Cartão de Débito"), "%": pct(v("Custo Cartão de Débito"))},
            {"CONTA": "  • Taxas Pix", "VALOR": v("Taxas Pix"), "%": pct(v("Taxas Pix"))},
            {"CONTA": "  • Taxas Voucher", "VALOR": v("Taxas Voucher"), "%": pct(v("Taxas Voucher"))},
            {"CONTA": "  • Mensalidade da Máquina", "VALOR": v("Mensalidade da Máquina"), "%": pct(v("Mensalidade da Máquina"))},
            {"CONTA": "----------------------------------------", "VALOR": None, "%": ""},
            {"CONTA": ('🔴 TOTAL DESPESAS OPERACIONAIS (provisório)' if cmv_auto is None
                       else '🔴 TOTAL DESPESAS OPERACIONAIS'),
             "VALOR": total_despesas_operacionais, "%": pct(total_despesas_operacionais)},
            {"CONTA": '🏆 RESULTADO OPERACIONAL', "VALOR": res_operacional, "%": pct(res_operacional)},
            {"CONTA": '🎁 Total Bonificação', "VALOR": bonificacao, "%": pct(bonificacao)},
            {"CONTA": '🏅 RESULTADO GERENCIAL (SEM NÃO OPERACIONAIS)', "VALOR": resultado_final_operacional, "%": pct(resultado_final_operacional)},
            {"CONTA": "──────── DESPESAS NÃO OPERACIONAIS ────────", "VALOR": None, "%": ""},
            {"CONTA": '  • Carro da Loja', "VALOR": v("Carro da Loja"), "%": pct(v("Carro da Loja"))},
            {"CONTA": '✈️ VIAGENS', "VALOR": total_viagens, "%": pct(total_viagens)},
            {"CONTA": '  • Despesas de Viagens', "VALOR": v("Despesas de Viagens"), "%": pct(v("Despesas de Viagens"))},
            {"CONTA": '  • Despesas de Convenção', "VALOR": v("Despesas de Convenção"), "%": pct(v("Despesas de Convenção"))},
            {"CONTA": '🗂️ DESPESAS ADMINISTRATIVAS', "VALOR": total_administrativas, "%": pct(total_administrativas)},
            {"CONTA": '  • Rateio de Escritório Administrativo', "VALOR": v("Rateio de Escritório Administrativo"), "%": pct(v("Rateio de Escritório Administrativo"))},
            {"CONTA": '  • Pessoal - Supervisor e Nutricionista', "VALOR": v("Pessoal - Supervisor e Nutricionista"), "%": pct(v("Pessoal - Supervisor e Nutricionista"))},
            {"CONTA": '🏦 EMPRÉSTIMOS', "VALOR": total_emprestimos, "%": pct(total_emprestimos)},
            {"CONTA": '  • Empréstimos Bancário', "VALOR": v("Empréstimos Bancário"), "%": pct(v("Empréstimos Bancário"))},
            {"CONTA": '  • Pronampe', "VALOR": v("Pronampe"), "%": pct(v("Pronampe"))},
            {"CONTA": '  • Juros de Empréstimos', "VALOR": v("Juros de Empréstimos"), "%": pct(v("Juros de Empréstimos"))},
            {"CONTA": '  • Empréstimo Folha de Pagamento', "VALOR": v("Empréstimo Folha de Pagamento"), "%": pct(v("Empréstimo Folha de Pagamento"))},
            {"CONTA": '🏗️ INVESTIMENTOS', "VALOR": total_investimentos, "%": pct(total_investimentos)},
            {"CONTA": '  • Capex', "VALOR": v("Capex"), "%": pct(v("Capex"))},
            {"CONTA": '👤 PRÓ-LABORE', "VALOR": total_pro_labore, "%": pct(total_pro_labore)},
            {"CONTA": '  • Pro Labore', "VALOR": v("Pro Labore"), "%": pct(v("Pro Labore"))},
            {"CONTA": '🔵 SUBTOTAL DESPESAS NÃO OPERACIONAIS', "VALOR": despesas_nao_operacionais, "%": pct(despesas_nao_operacionais)},
            {"CONTA": '🔴 TOTAL GERAL DE DESPESAS', "VALOR": total_geral_despesas, "%": pct(total_geral_despesas)},
            {"CONTA": '💰 RESULTADO FINAL (APÓS NÃO OPERACIONAIS)', "VALOR": res_final, "%": pct(res_final)},
        ]
        # Subtotal no fim de cada grupo: o título fica só com o nome do grupo
        # e o valor (o mesmo total de antes, sem recalcular) vai para a linha
        # "∑ SUBTOTAL ..." logo depois da última conta do grupo.
        GRUPOS_COM_SUBTOTAL = (
            "🏢 TOTAL OCUPAÇÃO", "👥 TOTAL PESSOAL", "🧾 TOTAL SERVIÇOS", "💡 TOTAL UTILIDADES",
            "🧹 MATERIAIS DE USO & CONSUMO", "🔧 MANUTENÇÃO", "🛵 DELIVERY",
            "📢 MARKETING & FRANQUEADOR", "💳 CUSTO FINANCEIRO", "✈️ VIAGENS",
            "🗂️ DESPESAS ADMINISTRATIVAS", "🏦 EMPRÉSTIMOS", "🏗️ INVESTIMENTOS", "👤 PRÓ-LABORE",
        )
        estrutura_com_subtotais, subtotal_pendente = [], None
        for linha_dre in estrutura_dre_spoleto:
            eh_item = linha_dre["CONTA"].startswith("  •")
            if subtotal_pendente and not eh_item:
                estrutura_com_subtotais.append(subtotal_pendente)
                subtotal_pendente = None
            if linha_dre["CONTA"] in GRUPOS_COM_SUBTOTAL:
                icone, nome_grupo = linha_dre["CONTA"].split(" ", 1)
                nome_grupo = nome_grupo.replace("TOTAL ", "", 1)
                estrutura_com_subtotais.append({"CONTA": f"{icone} {nome_grupo}", "VALOR": None, "%": ""})
                subtotal_pendente = {"CONTA": f"∑ SUBTOTAL {nome_grupo}",
                                     "VALOR": linha_dre["VALOR"], "%": linha_dre["%"]}
                continue
            estrutura_com_subtotais.append(linha_dre)
        if subtotal_pendente:
            estrutura_com_subtotais.append(subtotal_pendente)
        estrutura_dre_spoleto = estrutura_com_subtotais
        df_spoleto_view = pd.DataFrame(estrutura_dre_spoleto)
        df_spoleto_view["VALOR"] = df_spoleto_view["VALOR"].apply(lambda x: f"R$ {formatar_numero_br(x)}" if pd.notnull(x) else "")
        st.caption(
            "Critério gerencial: o Total Geral de Despesas inclui saídas como amortização "
            "de empréstimos e Capex, conforme o modelo enviado. Para uma DRE contábil, "
            "principal de empréstimos e investimentos normalmente não são despesas do período; "
            "consulte o contador para conciliação. Antes do inventário, compras são "
            "incluídas provisoriamente nas despesas operacionais, sem duplicar o CMV."
        )
        with st.container():
            st.markdown("### 📊 DRE atualizada conforme os lançamentos")
            if eh_editor:
                st.caption("Prévia dos valores editados. Clique em Salvar para gravar no Supabase.")
            else:
                st.caption("Demonstrativo somente para consulta, atualizado a partir dos lançamentos salvos no mês selecionado.")
            # Tabela em HTML: o st.dataframe não aceita negrito, só cor.
            import html as _html
            linhas_html = []
            for _, linha_dre in df_spoleto_view.iterrows():
                conta = str(linha_dre["CONTA"])
                valor = str(linha_dre["VALOR"] or "")
                perc = str(linha_dre["%"] or "")
                rotulo = conta.strip()
                if not rotulo or set(rotulo) <= set("-─ ") or "DESPESAS NÃO OPERACIONAIS ──" in rotulo:
                    classe = "sep"
                elif conta.startswith("  •"):
                    classe = "item"
                elif rotulo.startswith("∑"):
                    classe = "subtotal"
                elif "RESULTADO FINAL" in rotulo or "TOTAL GERAL DE DESPESAS" in rotulo:
                    classe = "final"
                elif not valor:
                    classe = "grupo"
                elif rotulo.startswith("(-)"):
                    classe = "item"
                else:
                    classe = "total"
                if classe == "sep":
                    texto_sep = "" if set(rotulo) <= set("- ") else _html.escape(rotulo.strip("─ "))
                    linhas_html.append(f'<tr class="sep"><td colspan="3">{texto_sep}</td></tr>')
                    continue
                linhas_html.append(
                    f'<tr class="{classe}"><td>{_html.escape(rotulo)}</td>'
                    f'<td class="num">{_html.escape(valor)}</td><td class="num">{_html.escape(perc)}</td></tr>')
            st.markdown(
                """<style>
                .dre-box{max-height:660px;overflow:auto;border:1px solid #e2e8f0;border-radius:10px}
                .dre-tab{width:100%;border-collapse:collapse;font-size:14px;color:#26364a}
                .dre-tab th{position:sticky;top:0;background:#f8fafc;color:#64748b;font-weight:600;
                            text-align:left;padding:10px 12px;border-bottom:1px solid #e2e8f0;z-index:1}
                .dre-tab td{padding:8px 12px;border-bottom:1px solid #eef2f7}
                .dre-tab td.num,.dre-tab th.num{text-align:right;white-space:nowrap}
                .dre-tab tr.item td:first-child{padding-left:30px}
                .dre-tab tr.grupo td{font-weight:700;color:#102b51;padding-top:14px}
                .dre-tab tr.subtotal td{font-weight:800;color:#102b51;background:#dbeafe;
                                        border-top:2px solid #93c5fd;border-bottom:2px solid #93c5fd}
                .dre-tab tr.total td{font-weight:700;color:#102b51;background:#f1f5f9}
                .dre-tab tr.final td{font-weight:800;color:#0f172a;background:#bfdbfe;font-size:15px}
                .dre-tab tr.sep td{padding:4px 12px;background:#ffffff;color:#64748b;
                                   font-size:12px;font-weight:700;text-align:center;letter-spacing:1px}
                </style>"""
                '<div class="dre-box"><table class="dre-tab"><thead><tr><th>CONTA</th>'
                '<th class="num">VALOR</th><th class="num">%</th></tr></thead><tbody>'
                + "".join(linhas_html) + "</tbody></table></div>",
                unsafe_allow_html=True,
            )
            st.markdown(
                f"**Total despesas operacionais:** R$ {formatar_numero_br(total_despesas_operacionais)}"
                f"  |  **Subtotal não operacionais:** R$ {formatar_numero_br(despesas_nao_operacionais)}"
                f"  |  **Total geral:** R$ {formatar_numero_br(total_geral_despesas)}"
            )

        with st.expander("🛵 Auditoria das taxas iFood — impacto no resultado", expanded=False):
            st.write(f"Taxa paga pela utilização da plataforma iFood: **R$ {formatar_numero_br(despesa_entregas)}**")
            st.write(f"Total de despesas operacionais incluindo a taxa da plataforma iFood: **R$ {formatar_numero_br(total_despesas_operacionais)}**")
            st.write(f"Resultado final sem essa despesa (simulação): **R$ {formatar_numero_br(resultado_sem_despesa_entregas)}**")
            st.write(f"Resultado final após descontar a taxa iFood: **R$ {formatar_numero_br(res_final)}**")
            st.caption("A diferença entre os dois resultados é exatamente a taxa paga à plataforma iFood. Nenhum lançamento é alterado no banco.")

        with st.expander("🔎 Conferência dos subtotais — veja de onde vem o Total de Despesas"):
            st.markdown("**Despesas operacionais — composição sem duplicidade**")
            st.dataframe(
                pd.DataFrame([
                    {"Grupo": nome, "Valor (R$)": formatar_numero_br(valor)}
                    for nome, valor in grupos_operacionais.items()
                ]), hide_index=True, use_container_width=True,
            )
            st.markdown(f"**Subtotal operacional: R$ {formatar_numero_br(total_despesas_operacionais)}**")
            st.markdown("**Despesas não operacionais — composição**")
            st.dataframe(
                pd.DataFrame([
                    {"Grupo": nome, "Valor (R$)": formatar_numero_br(valor)}
                    for nome, valor in grupos_nao_operacionais.items()
                ]), hide_index=True, use_container_width=True,
            )
            st.markdown(f"**Subtotal não operacional: R$ {formatar_numero_br(despesas_nao_operacionais)}**")
            st.markdown(f"### Total geral de despesas: R$ {formatar_numero_br(total_geral_despesas)}")
            st.caption(
                "Antes de fechar o inventário, as compras entram provisoriamente no total operacional. "
                "Após o fechamento, o CMV consolidado substitui as compras no cálculo, sem duplicidade."
            )

        # Conciliação de referência: não modifica lançamentos nem força o lucro.
        if mes_ativo == "2026-09":
            with st.expander("🧾 Auditoria de setembro/2026 — comparação com o consultor", expanded=True):
                st.warning("Diferenças em relação à planilha do consultor. Os valores de referência são para conferência; NÃO substituem lançamentos ou o inventário.")
                referencias = [
                    ("Faturamento", venda_bruta, 256215.77),
                    ("Impostos", imp_fed + imp_est, 31476.30 + 2319.74),
                    ("CMV sem fretes", cmv_para_resultado, 76268.05),
                    ("Fretes", cmv_fret, 9653.23),
                    ("Pessoal", total_pess, 35177.15),
                    ("Ocupação", total_ocup, 21913.46),
                    ("Utilidades", total_util, 6886.93),
                    ("Manutenção", total_manut, 1349.60),
                    ("Serviços", total_serv, 2765.18),
                    ("Material de uso e consumo", total_mat, 2606.07),
                    ("Royalties", v("Royalties"), 15372.95),
                    ("Fundo de Marketing", v("Fundo de Marketing"), 5124.32),
                    ("Custos financeiros", total_fin, 1618.83),
                    ("Despesas de Delivery", total_deliv, 7143.79),
                    ("Resultado gerencial (sem não operacionais)", resultado_final_operacional, 36540.18),
                ]
                linhas_auditoria = [{"Conta": nome,
                    "Site (R$)": round(site, 2), "Consultor (R$)": round(ref, 2),
                    "Diferença site - consultor (R$)": round(site-ref, 2)}
                    for nome, site, ref in referencias]
                st.dataframe(pd.DataFrame(linhas_auditoria), hide_index=True,
                    use_container_width=True, column_config={
                    c: st.column_config.NumberColumn(c, format="R$ %.2f")
                    for c in ("Site (R$)", "Consultor (R$)", "Diferença site - consultor (R$)")})
                st.markdown("**Memória de cálculo do CMV do inventário**")
                if cmv_auto is not None:
                    st.write(f"Estoque inicial: R$ {formatar_numero_br(cmv_auto['Estoque Inicial'])}"
                        f" | Compras elegíveis: R$ {formatar_numero_br(cmv_auto['Compras Elegíveis'])}"
                        f" | Estoque final: R$ {formatar_numero_br(cmv_auto['Estoque Final'])}")
                    st.caption("CMV = estoque inicial + compras elegíveis − estoque final. Fretes são exibidos separadamente e entram uma única vez nas despesas.")
                else:
                    st.info("Inventário não fechado: o site utiliza compras provisórias, não CMV apurado.")
                if not df_l.empty:
                    categorias_cmv = {"Alimentos", "Bebidas", "Descartáveis"}
                    candidatos = df_l[(df_l['dre'].isin(['Alimentos', 'Bebidas', 'Descartáveis']))
                        & (~df_l['detalhamento'].isin(categorias_cmv))]
                    if not candidatos.empty:
                        st.error(f"Há {len(candidatos)} lançamentos em grupos de compras cujo detalhamento não é elegível para o CMV automático. Confira as classificações.")
                        st.dataframe(candidatos[['id','data','fornecedor','valor','dre','classificacao','detalhamento']],
                            hide_index=True, use_container_width=True)
                st.caption("A referência do consultor usa CMV de R$ 76.268,05. É necessário validar se corresponde a compras ou a CMV de estoque. Não alteramos a fórmula automaticamente.")

        st.markdown("### 📥 Baixar Relatório")
        dados_excel = gerar_excel_dre(NOMES_MESES[mes_ativo], pd.DataFrame(estrutura_dre_spoleto), df_l)
        st.download_button(
            label="📊 Baixar DRE com Painel e Gráficos (.xlsx)",
            data=dados_excel,
            file_name=f"DRE_Spoleto_{mes_ativo}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            use_container_width=True,
        )

    # ==============================================================================
    # 2. ABA DE ESCANEAR NOTA & ALIMENTAR DRE
    # ==============================================================================
elif menu.startswith("📸 Escanear"):
    st.subheader(f"📸 Escanear Nota Fiscal para o DRE de: {NOMES_MESES[mes_ativo]}")
    st.info("💡 Classificações: **Demais Alimentos, Descartáveis, Limpeza, Materiais de Uso e Consumo, Utensílios, Bebidas, Horte, Uniformes, Uniforme e Alimentação Funcionário**.")

    ukey = st.session_state.uploader_key
    aba_foto, aba_cam, aba_arq, aba_manual = st.tabs([
        "📸 Fotos / Galeria", "🖥️ Câmara ao Vivo",
        "📁 Arquivo (XML / Excel / PDF)", "✍️ Lançar Nota Manualmente"
    ])

    st.caption("🤖 A IA é sempre a primeira opção. Se não conseguir ler a nota, o leitor fiscal local será acionado automaticamente.")

    with aba_manual:
        st.markdown("#### ✍️ Cadastro manual de nota fiscal")
        st.caption(
            "Preencha o fornecedor e os produtos. Você poderá revisar a nota "
            "antes de gravá-la no Supabase e na DRE."
        )
        # Fornecedores ativos do cadastro central: nome e CNPJ vêm do mesmo registro.
        # Não escreve nem altera os dados financeiros ou fiscais do cadastro.
        try:
            preparar_cadastro_fornecedores()
            with conectar_db() as conn, conn.cursor() as cur:
                cur.execute("""SELECT id, nome, cnpj, categoria
                               FROM cadastro_fornecedores_spoleto
                               WHERE ativo=TRUE ORDER BY nome, id""")
                fornecedores_para_manual = cur.fetchall()
        except Exception as erro:
            fornecedores_para_manual = []
            st.error(f"Não foi possível consultar o cadastro de fornecedores: {erro}")

        # Fora do formulário: o Streamlit atualiza imediatamente a escolha.
        # Dentro de st.form, alterações só aparecem após clicar em Enviar.
        tipo_fornecedor_manual = st.radio(
            "Como deseja informar o fornecedor?",
            ["Fornecedor já cadastrado", "Fornecedor não cadastrado"],
            horizontal=True,
            key=f"tipo_fornecedor_manual_{ukey}",
        )
        with st.form(key=f"form_nota_manual_{ukey}"):
            opcoes_fornecedor = {int(f[0]): f for f in fornecedores_para_manual}
            fornecedor_id_manual = None
            nome_fornecedor_avulso = ""
            cnpj_fornecedor_avulso = ""
            if tipo_fornecedor_manual == "Fornecedor já cadastrado":
                fornecedor_id_manual = st.selectbox(
                    "Fornecedor cadastrado",
                    options=list(opcoes_fornecedor),
                    index=None,
                    placeholder="Selecione um fornecedor já cadastrado",
                    format_func=lambda fid: (
                        f"{opcoes_fornecedor[fid][1]} — {opcoes_fornecedor[fid][3]}"
                        + (f" — CNPJ {opcoes_fornecedor[fid][2]}" if opcoes_fornecedor[fid][2] else "")
                    ),
                    disabled=not bool(opcoes_fornecedor),
                )
                if not opcoes_fornecedor:
                    st.info("Nenhum fornecedor ativo cadastrado. Escolha 'Fornecedor não cadastrado' para lançar normalmente.")
                else:
                    st.caption("Nome e CNPJ vêm do cadastro central.")
            else:
                nome_fornecedor_avulso = st.text_input(
                    "Nome do fornecedor (sem cadastro)",
                    placeholder="Ex.: Compra avulsa / Mercado do bairro",
                )
                cnpj_fornecedor_avulso = st.text_input(
                    "CNPJ (opcional)", placeholder="Deixe em branco se não houver",
                )
                st.caption("Este lançamento não cadastra o fornecedor automaticamente. Você poderá cadastrá-lo depois, se desejar.")

            st.markdown("**Produtos da nota**")
            st.caption(
                "Adicione ou exclua linhas pelo editor. Informe quantidade e preço "
                "unitário; o subtotal será calculado na revisão quando estiver zerado."
            )
            df_manual_base = pd.DataFrame([
                {
                    "Produto": "", "Quantidade": 1.0, "Unid": "UN",
                    "PrecoUnitario": 0.0, "TotalItem": 0.0,
                    "Categoria": "Demais Alimentos"
                }
                for _ in range(3)
            ])
            df_manual = st.data_editor(
                df_manual_base,
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                key=f"editor_manual_{ukey}",
                column_config={
                    "Produto": st.column_config.TextColumn("Produto", required=True),
                    "Quantidade": st.column_config.NumberColumn(
                        "Quantidade", min_value=0.0, format="%.3f"
                    ),
                    "Unid": st.column_config.TextColumn("Unidade"),
                    "PrecoUnitario": st.column_config.NumberColumn(
                        "Preço unitário (R$)", min_value=0.0, format="%.2f"
                    ),
                    "TotalItem": st.column_config.NumberColumn(
                        "Subtotal (R$) — opcional", min_value=0.0, format="%.2f"
                    ),
                    "Categoria": st.column_config.SelectboxColumn(
                        "Classificação", options=LISTA_7_CATEGORIAS, required=True
                    ),
                },
            )
            preparar_manual = st.form_submit_button(
                "📋 Revisar nota manual", type="primary", use_container_width=True
            )

        if preparar_manual:
            fornecedor_selecionado = opcoes_fornecedor.get(fornecedor_id_manual)
            if tipo_fornecedor_manual == "Fornecedor já cadastrado":
                fornecedor_limpo = str(fornecedor_selecionado[1]).strip() if fornecedor_selecionado else ""
                cnpj_manual = str(fornecedor_selecionado[2] or "Não informado") if fornecedor_selecionado else "Não informado"
            else:
                fornecedor_limpo = nome_fornecedor_avulso.strip()
                cnpj_manual = cnpj_fornecedor_avulso.strip() or "Não informado"
            df_validar = df_manual.copy()
            df_validar["Produto"] = df_validar["Produto"].fillna("").astype(str).str.strip()
            df_validar = df_validar[df_validar["Produto"] != ""].copy()
            for coluna in ("Quantidade", "PrecoUnitario", "TotalItem"):
                df_validar[coluna] = pd.to_numeric(
                    df_validar[coluna], errors="coerce"
                ).fillna(0.0)
            df_validar["Categoria"] = df_validar["Categoria"].fillna(
                "Demais Alimentos"
            )
            df_validar["Unid"] = df_validar["Unid"].fillna("UN")
            sem_subtotal = df_validar["TotalItem"] <= 0
            df_validar.loc[sem_subtotal, "TotalItem"] = (
                df_validar.loc[sem_subtotal, "Quantidade"]
                * df_validar.loc[sem_subtotal, "PrecoUnitario"]
            )
            if not fornecedor_limpo:
                st.error("Selecione um fornecedor cadastrado ou informe o nome do fornecedor avulso.")
            elif df_validar.empty:
                st.error("Inclua pelo menos um produto.")
            elif (df_validar["TotalItem"] <= 0).any():
                st.error(
                    "Todos os produtos precisam ter subtotal maior que zero. "
                    "Informe quantidade e preço, ou preencha o subtotal."
                )
            elif not df_validar["Categoria"].isin(LISTA_7_CATEGORIAS).all():
                st.error("Revise a classificação dos produtos.")
            else:
                st.session_state["nota_origem_manual"] = True
                st.session_state.dados_extraidos = {
                    "razao_social": fornecedor_limpo,
                    "cnpj": cnpj_manual.strip() or "Não informado",
                    "valor_total": round(float(df_validar["TotalItem"].sum()), 2),
                    "itens": df_validar[
                        ["Produto", "Quantidade", "Unid",
                         "PrecoUnitario", "TotalItem", "Categoria"]
                    ].to_dict(orient="records"),
                }
                st.success(
                    "Nota manual preparada! Confira a seção 'Resumo da Compra' "
                    "abaixo e clique em 'Confirmar & Lançar no DRE'."
                )


    with aba_foto:
        st.markdown("**Escolha como as fotos devem ser interpretadas:**")
        modo_fotos = st.radio(
            "Organização das fotos",
            ["Notas diferentes (uma nota por foto)", "Uma única nota com várias páginas"],
            horizontal=True, key="modo_fotos_nota",
        )
        f_upload = st.file_uploader(
            "Selecione as fotos dos cupons/notas:", type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=True, key=f"file_uploader_{ukey}"
        )
        if f_upload and modo_fotos.startswith("Notas diferentes"):
            st.caption(f"{len(f_upload)} nota(s) selecionada(s). Cada imagem será lida separadamente, sem juntar supermercados.")
            if st.button("🚀 Destrinchar todas as notas separadamente", type="primary", key=f"btn_lote_{ukey}"):
                if st.session_state.dados_extraidos or st.session_state.fila_notas_individuais:
                    st.warning("Conclua ou descarte a nota em revisão e a fila atual antes de iniciar outro lote.")
                else:
                    fila_nova = []
                    falhas = []
                    progresso = st.progress(0, text="Iniciando leitura das notas...")
                    regras_fallback = None
                    for idx, arquivo in enumerate(f_upload):
                        progresso.progress(idx / len(f_upload), text=f"Lendo nota {idx + 1}/{len(f_upload)}: {arquivo.name}")
                        dados_imagem = arquivo.getvalue()
                        resultado = processar_multiplas_imagens_com_ia([dados_imagem], api_key)
                        if not resultado:
                            try:
                                if regras_fallback is None:
                                    regras_fallback = carregar_regras()
                                resultado = ler_imagem_ocr(dados_imagem, regras_fallback)
                            except Exception:
                                resultado = None
                        if isinstance(resultado, dict) and resultado.get("itens"):
                            fila_nova.append({"nome": arquivo.name, "dados": resultado})
                        else:
                            falhas.append(arquivo.name)
                    progresso.progress(1.0, text="Leitura do lote concluída")
                    st.session_state.falhas_notas_lote = falhas
                    if fila_nova:
                        st.session_state.fila_notas_individuais = fila_nova
                        st.session_state.fotos_acumuladas = []
                        avancar_fila_notas()
                        st.rerun()
                    else:
                        st.error("Nenhuma nota foi identificada. As imagens originais não foram gravadas no banco.")
        elif f_upload and st.button("➕ Carregar páginas da mesma nota", key=f"btn_add_f_{ukey}"):
            st.session_state.fotos_acumuladas = [f.getvalue() for f in f_upload]
            st.success(f"{len(f_upload)} página(s) da mesma nota carregada(s)!")

    with aba_cam:
        f_cam = st.camera_input("Capturar foto", key=f"cam_input_{ukey}")
        if f_cam and st.button("➕ Adicionar captura à fila", key=f"btn_add_cam_{ukey}"):
            st.session_state.fotos_acumuladas = [f_cam.getvalue()]
            st.success("Foto capturada pronta para leitura!")

    if st.session_state.fotos_acumuladas:
        st.write(f"**Total acumulado:** {len(st.session_state.fotos_acumuladas)} foto(s)")
        col_proc, col_desc = st.columns([2, 1])
        with col_proc:
            if st.button("🚀 Processar Fotos com IA & Destrinchar", type="primary", use_container_width=True):
                with st.spinner("🤖 Lendo itens e classificando os produtos..."):
                    res = processar_multiplas_imagens_com_ia(st.session_state.fotos_acumuladas, api_key)
                    if res:
                        st.session_state.dados_extraidos = res
                    # Em caso de falha, não cria nota fictícia nem limpa as fotos.
                    else:
                        st.info("A IA não conseguiu ler a nota. Tentando agora o leitor fiscal local (OCR)...")
                        try:
                            regras_fallback = carregar_regras()
                            if len(st.session_state.fotos_acumuladas) != 1:
                                st.warning("O OCR alternativo trabalha com uma foto por vez. Para evitar duplicidades, envie uma foto única ou use o lançamento manual.")
                            else:
                                res_local = ler_imagem_ocr(st.session_state.fotos_acumuladas[0], regras_fallback)
                                st.session_state.dados_extraidos = res_local
                                st.success("Leitura alternativa concluída. Confira cuidadosamente os itens, fornecedor e total antes de salvar.")
                        except Exception as erro_fallback:
                            st.warning(f"O leitor alternativo também não conseguiu separar os itens: {erro_fallback}")
                            st.info("As fotos continuam disponíveis. Você pode tentar novamente ou lançar a nota manualmente.")
                if st.session_state.dados_extraidos:
                    st.rerun()
        with col_desc:
            if st.button("🗑️ Descartar Fotos", use_container_width=True):
                resetar_processamento_nota()
                st.rerun()

    with aba_arq:
        documentos = st.file_uploader(
            "Enviar várias notas XML, PDF ou Excel (fornecedores diferentes):",
            type=["xml", "xlsx", "xls", "pdf"],
            accept_multiple_files=True,
            key=f"doc_uploader_{ukey}",
        )
        if documentos:
            st.caption(
                f"{len(documentos)} arquivo(s) selecionado(s). Cada arquivo será interpretado "
                "como uma nota independente, com fornecedor, CNPJ e produtos próprios."
            )
            if st.button("🚀 Destrinchar arquivos separadamente", type="primary", key=f"btn_doc_{ukey}"):
                if st.session_state.dados_extraidos or st.session_state.fila_notas_individuais:
                    st.warning("Conclua ou descarte a nota em revisão e a fila atual antes de iniciar outro lote.")
                else:
                    fila_nova = []
                    falhas = []
                    progresso = st.progress(0, text="Preparando leitura dos documentos...")
                    for indice, documento in enumerate(documentos):
                        progresso.progress(
                            indice / len(documentos),
                            text=f"Lendo documento {indice + 1}/{len(documentos)}: {documento.name}",
                        )
                        try:
                            resultado = processar_documento_fiscal_individual(documento, api_key)
                        except Exception as erro:
                            st.warning(f"Falha ao ler {documento.name}: {type(erro).__name__}.")
                            resultado = None
                        if isinstance(resultado, dict) and resultado.get("itens"):
                            fila_nova.append({"nome": documento.name, "dados": resultado})
                        else:
                            falhas.append(documento.name)
                    progresso.progress(1.0, text="Leitura dos documentos concluída")
                    st.session_state.falhas_notas_lote = falhas
                    if fila_nova:
                        st.session_state.fila_notas_individuais = fila_nova
                        avancar_fila_notas()
                        st.rerun()
                    else:
                        st.error("Nenhum documento pôde ser lido. Nenhuma nota foi gravada.")

    # ----------------- REVISÃO DA NOTA -----------------
    if st.session_state.falhas_notas_lote:
        st.warning("Arquivos/fotos que precisam de nova leitura individual: " + ", ".join(st.session_state.falhas_notas_lote))
    if st.session_state.dados_extraidos and st.session_state.get("nome_nota_ativa"):
        st.info("📄 Revisando: **" + st.session_state["nome_nota_ativa"] + "** — "
                + str(len(st.session_state.fila_notas_individuais))
                + " nota(s) aguardando. Cada nota será gravada individualmente após sua confirmação.")
    if st.session_state.dados_extraidos:
        dados = st.session_state.dados_extraidos
        st.markdown("---")
        st.subheader("📋 Resumo da Compra")

        c_a, c_b, c_c = st.columns(3)
        with c_a:
            fornec_input = st.text_input("Fornecedor / Emitente:", value=dados.get("razao_social") or "Fornecedor não identificado")
        with c_b:
            cnpj_input = st.text_input("CNPJ:", value=dados.get("cnpj") or "Não informado")
        with c_c:
            st.metric("Valor Total Identificado", f"R$ {numero_seguro(dados.get('valor_total')):,.2f}")

        st.markdown("#### 🧾 Identificação fiscal da nota")
        c_num, c_ser, c_mod = st.columns(3)
        with c_num:
            numero_nota_input = st.text_input("Número da nota (opcional)", value=str(dados.get("numero_nota") or ""), key=f"nf_num_{ukey}")
        with c_ser:
            serie_nota_input = st.text_input("Série (opcional)", value=str(dados.get("serie_nota") or ""), key=f"nf_serie_{ukey}")
        with c_mod:
            modelo_nota_input = st.text_input("Modelo fiscal (opcional, ex.: 55)", value=str(dados.get("modelo_nota") or ""), key=f"nf_mod_{ukey}")
        data_extraida = normalizar_data_fiscal(dados.get("data_emissao"))
        data_nota_escolhida = st.date_input(
            "📅 Data da compra / emissão",
            value=data_extraida or date.today(),
            format="DD/MM/YYYY",
            key=f"data_nota_revisao_{ukey}",
            help="Preenchida automaticamente quando identificada na nota; confira antes de lançar.",
        )
        if not data_extraida:
            st.info("Data não identificada: foi sugerida a data de hoje. Ajuste para a data real da compra, se necessário.")
        if not all((numero_nota_input.strip(), serie_nota_input.strip(), modelo_nota_input.strip())):
            st.info("Identificação fiscal incompleta: você pode lançar sem esses dados. Para notas fiscais identificadas, preencha todos os campos para ativar o bloqueio por número.")
        if numero_nota_input.strip() and serie_nota_input.strip() and modelo_nota_input.strip() and normalizar_identificador_fiscal(cnpj_input):
            duplicada = consultar_nota_duplicada(cnpj_input, numero_nota_input, serie_nota_input, modelo_nota_input)
            if duplicada:
                st.error(f"⛔ Esta nota já foi registrada no mês {duplicada[0]}. O sistema bloqueará uma nova gravação.")
        else:
            duplicada = None
        if data_nota_escolhida and data_nota_escolhida.strftime("%Y-%m") != mes_ativo:
            st.error("⚠️ Data de emissão diferente do mês de trabalho selecionado. Troque o mês para lançar corretamente.")
        st.caption("A data original de inclusão no sistema continua registrada. Os cálculos da DRE não foram modificados.")
        if st.session_state.get("nota_origem_manual", False):
            st.info("Lançamento manual: compras repetidas do mesmo fornecedor, com igual descrição e valor, são permitidas. Confira a data antes de confirmar.")

        df_itens = pd.DataFrame(dados.get("itens", []))
        colunas_padrao = ["Produto", "Quantidade", "Unid", "PrecoUnitario", "TotalItem", "Categoria"]
        if df_itens.empty:
            st.warning("Nenhum produto foi extraído. Você pode adicionar linhas manualmente.")
            df_itens = pd.DataFrame(columns=colunas_padrao)
        if "Classificacao" in df_itens.columns and "Categoria" not in df_itens.columns:
            df_itens.rename(columns={"Classificacao": "Categoria"}, inplace=True)
        for col in colunas_padrao:
            if col not in df_itens.columns:
                if col == "Categoria":
                    df_itens[col] = "Demais Alimentos"
                elif col == "Unid":
                    df_itens[col] = "UN"
                elif col == "Produto":
                    df_itens[col] = ""
                else:
                    df_itens[col] = 0.0
        df_itens = df_itens[colunas_padrao]
        df_itens["Categoria"] = df_itens["Categoria"].apply(
            lambda x: x if x in LISTA_7_CATEGORIAS else "Demais Alimentos"
        )
        for col in ["Quantidade", "PrecoUnitario", "TotalItem"]:
            df_itens[col] = pd.to_numeric(df_itens[col], errors="coerce").fillna(0.0)

        st.write("👇 **Revise os produtos e valores antes de lançar no DRE:**")
        df_edit = st.data_editor(
            df_itens,
            column_config={
                "Categoria": st.column_config.SelectboxColumn("Categoria", options=LISTA_7_CATEGORIAS, required=True),
                "Produto": st.column_config.TextColumn("Produto", required=True),
                "Quantidade": st.column_config.NumberColumn("Qtd", format="%.3f", min_value=0.0),
                "Unid": st.column_config.TextColumn("Unid"),
                "PrecoUnitario": st.column_config.NumberColumn("Preço Unit. (R$)", format="R$ %.2f", min_value=0.0),
                "TotalItem": st.column_config.NumberColumn("Total Item (R$)", format="R$ %.2f", min_value=0.0, required=True),
            },
            use_container_width=True,
            num_rows="dynamic",
            key=f"editor_nota_ativa_{ukey}",
        )

        df_edit = df_edit.copy()
        for col in ["Quantidade", "PrecoUnitario", "TotalItem"]:
            df_edit[col] = pd.to_numeric(df_edit[col], errors="coerce").fillna(0.0)
        df_edit["Produto"] = df_edit["Produto"].fillna("").astype(str).str.strip()
        # Calcula o total quando ele estiver vazio/zerado e houver quantidade e preço unitário.
        mascara_calcular = (df_edit["TotalItem"] <= 0) & (df_edit["Quantidade"] > 0) & (df_edit["PrecoUnitario"] > 0)
        df_edit.loc[mascara_calcular, "TotalItem"] = (
            df_edit.loc[mascara_calcular, "Quantidade"] * df_edit.loc[mascara_calcular, "PrecoUnitario"]
        )

        itens_com_nome = df_edit[df_edit["Produto"] != ""]
        somas_cat = itens_com_nome.groupby("Categoria")["TotalItem"].sum().to_dict()
        soma_total_itens = float(itens_com_nome["TotalItem"].sum())

        st.write("#### 📊 Subtotais por Categoria:")
        if somas_cat:
            c_grid = st.columns(min(len(somas_cat), 4))
            for idx, (cl_n, val_n) in enumerate(somas_cat.items()):
                c_grid[idx % 4].metric(cl_n, f"R$ {val_n:,.2f}")
        else:
            st.info("Adicione produtos à tabela para visualizar os subtotais.")

        st.markdown("---")
        st.subheader("💳 Boleto da nota (opcional)")
        incluir_boleto_nota = st.checkbox(
            "Quero cadastrar o boleto desta nota junto com o lançamento",
            value=False, key=f"incluir_boleto_nota_{ukey}"
        )
        dados_boleto_nota = None
        if incluir_boleto_nota:
            preparar_tabela_boletos()
            preparar_cadastro_fornecedores()
            with conectar_db() as conn, conn.cursor() as cur:
                cur.execute("SELECT id, nome, cnpj FROM cadastro_fornecedores_spoleto WHERE ativo=TRUE ORDER BY nome, id")
                fornecedores_boleto_nota = cur.fetchall()
            if not fornecedores_boleto_nota:
                st.warning("Não há fornecedores ativos cadastrados. Cadastre o fornecedor primeiro para incluir o boleto.")
                # Força a validação a impedir que a opção marcada seja ignorada.
                dados_boleto_nota = {"fornecedor_id": 0}
            else:
                mapa_boleto_nota = {int(f[0]): f for f in fornecedores_boleto_nota}
                cnpj_nota_norm = re.sub(r"\D", "", cnpj_input or "")
                nome_nota_norm = " ".join(str(fornec_input or "").upper().split())
                indice_fornecedor = 0
                for idx_f, forn in enumerate(fornecedores_boleto_nota):
                    cnpj_forn = re.sub(r"\D", "", str(forn[2] or ""))
                    nome_forn = " ".join(str(forn[1] or "").upper().split())
                    if (cnpj_nota_norm and cnpj_forn == cnpj_nota_norm) or (nome_nota_norm and nome_forn == nome_nota_norm):
                        indice_fornecedor = idx_f
                        break
                st.caption("O boleto será salvo no controle de Boletos, separado da DRE. O valor da nota não será lançado novamente como despesa.")
                chave_cb_nota = f"codigo_boleto_nota_{ukey}"
                chave_ld_nota = f"linha_boleto_nota_{ukey}"
                chave_venc_nota = f"vencimento_boleto_nota_{ukey}"
                chave_valor_nota = f"valor_boleto_nota_{ukey}"
                st.session_state.setdefault(chave_venc_nota, date.today())
                st.session_state.setdefault(chave_valor_nota, max(0.01, round(float(soma_total_itens), 2)))

                # Câmera abre automaticamente ao incluir o boleto; preenche os campos abaixo.
                modo_leitura_codigo = st.radio(
                    "Como ler o código de barras?",
                    ["📸 Câmera do celular (recomendado)", "🖥️ Câmera na página", "⌨️ Digitar"],
                    horizontal=True, key=f"modo_leitura_codigo_boleto_{ukey}",
                    help="A câmera do celular tem foco automático e alta resolução. "
                         "A câmera na página não permite focar e costuma sair borrada de perto.")
                foto_codigo = None
                if modo_leitura_codigo.startswith("📸"):
                    st.caption("Toque abaixo e escolha **Tirar Foto**. Fotografe o boleto inteiro ou só a parte "
                               "do código, deitado na horizontal e com boa luz. Toque na tela para focar antes de tirar.")
                    foto_codigo = st.file_uploader("Foto do boleto", type=["jpg", "jpeg", "png", "webp"],
                                                   key=f"foto_nativa_boleto_nota_{ukey}")
                elif modo_leitura_codigo.startswith("🖥️"):
                    st.caption("Afaste um pouco o boleto (uns 20 cm) para a câmera conseguir focar.")
                    foto_codigo = st.camera_input("Fotografar o código de barras do boleto",
                                                  key=f"camera_boleto_nota_{ukey}")
                if foto_codigo is not None:
                    chave_msg_cam = f"camera_boleto_nota_msg_{ukey}"
                    bytes_foto = foto_codigo.getvalue()
                    # Guarda a foto original para salvar junto com o boleto.
                    st.session_state[f"foto_original_boleto_nota_{ukey}"] = bytes_foto
                    hash_foto = hashlib.sha256(bytes_foto).hexdigest()
                    chave_hash_cam = f"camera_boleto_nota_hash_{ukey}"
                    # Cada foto é lida uma única vez, sem repetir chamadas à IA a cada interação.
                    if st.session_state.get(chave_hash_cam) != hash_foto:
                        st.session_state[chave_hash_cam] = hash_foto
                        try:
                            with st.spinner("Lendo o código de barras..."):
                                leitura = ler_codigo_boleto_imagem(bytes_foto)
                        except Exception as erro_cam:
                            st.session_state[chave_msg_cam] = ("erro", f"Não foi possível ler o código: {erro_cam}. Tire outra foto ou digite o código.")
                        else:
                            if leitura["valido"]:
                                st.session_state[chave_cb_nota] = leitura["codigo_barras"]
                                st.session_state[chave_ld_nota] = leitura["linha_digitavel"]
                                if leitura.get("valor", 0) >= 0.01:
                                    st.session_state[chave_valor_nota] = round(leitura["valor"], 2)
                                if leitura.get("vencimento"):
                                    st.session_state[chave_venc_nota] = leitura["vencimento"]
                                st.session_state[chave_msg_cam] = ("ok", f"✅ Código lido ({leitura['origem']}) e conferido pelo dígito verificador. Confira valor e vencimento abaixo.")
                            elif leitura["linha_digitavel"]:
                                st.session_state[chave_ld_nota] = leitura["linha_digitavel"]
                                st.session_state[chave_msg_cam] = ("aviso", "Linha digitável lida, mas o dígito verificador não confere. Confira os números com o boleto ou tire outra foto.")
                            else:
                                st.session_state[chave_msg_cam] = ("erro", "Não consegui ler o código nesta foto. Aproxime a câmera, evite reflexos e tente novamente, ou digite o código.")
                    tipo_msg, texto_msg = st.session_state.get(chave_msg_cam, ("", ""))
                    if texto_msg:
                        {"ok": st.success, "aviso": st.warning, "erro": st.error}.get(tipo_msg, st.info)(texto_msg)

                cbn1, cbn2 = st.columns(2)
                with cbn1:
                    fornecedor_boleto_nota_id = st.selectbox(
                        "Fornecedor do boleto", options=list(mapa_boleto_nota), index=indice_fornecedor,
                        format_func=lambda fid: f"{mapa_boleto_nota[fid][1]}" + (f" — CNPJ {mapa_boleto_nota[fid][2]}" if mapa_boleto_nota[fid][2] else ""),
                        key=f"fornecedor_boleto_nota_{ukey}"
                    )
                    codigo_boleto_nota = st.text_input("Código de barras (44 dígitos)", key=chave_cb_nota)
                    linha_boleto_nota = st.text_input("Linha digitável (47 ou 48 dígitos)", key=chave_ld_nota)
                with cbn2:
                    vencimento_boleto_nota = st.date_input("Vencimento do boleto", format="DD/MM/YYYY", key=chave_venc_nota)
                    valor_boleto_nota = st.number_input("Valor do boleto (R$)", min_value=0.01, step=0.01, key=chave_valor_nota)
                    descricao_boleto_nota = st.text_input("Referência do boleto", value=f"Nota {numero_nota_input.strip()}".strip(), key=f"descricao_boleto_nota_{ukey}")
                dados_boleto_nota = {
                    "fornecedor_id": int(fornecedor_boleto_nota_id),
                    "codigo_barras": codigo_boleto_nota,
                    "linha_digitavel": linha_boleto_nota,
                    "vencimento": vencimento_boleto_nota,
                    "valor": valor_boleto_nota,
                    "descricao": descricao_boleto_nota,
                    "arquivo": st.session_state.get(f"foto_original_boleto_nota_{ukey}"),
                }
                if dados_boleto_nota["arquivo"]:
                    st.caption("📎 A foto do boleto será salva junto com ele e poderá ser baixada na tela de Boletos.")

        st.markdown("---")
        col_save_det, col_canc = st.columns([2, 1])
        # A confirmação pertence a esta nota e a este mês; outra nota exige nova confirmação.
        identidade_nota = hashlib.sha256(json.dumps({
            "mes": mes_ativo,
            "fornecedor": fornec_input.strip(),
            "cnpj": cnpj_input.strip(),
            "data": data_nota_escolhida.isoformat() if data_nota_escolhida else "",
            "numero": numero_nota_input, "serie": serie_nota_input, "modelo": modelo_nota_input,
            "itens": df_edit.to_dict(orient="records"),
        }, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:20]
        st.warning(f"⚠️ ATENÇÃO: esta nota será lançada em **{NOMES_MESES[mes_ativo]}**. Confira o mês antes de salvar.")
        mes_confirmado = st.checkbox(
            f"Confirmo que quero lançar esta nota em {NOMES_MESES[mes_ativo]}",
            value=False,
            key=f"confirmacao_mes_nota_{identidade_nota}",
        )
        with col_save_det:
            if st.button(f"🚀 Confirmar & Lançar no DRE ({NOMES_MESES[mes_ativo]})", type="primary", use_container_width=True, disabled=(not mes_confirmado or bool(duplicada) or not data_nota_escolhida or data_nota_escolhida.strftime("%Y-%m") != mes_ativo)):
                linhas_preenchidas = df_edit[df_edit["Produto"] != ""].copy()
                linhas_validas = linhas_preenchidas[linhas_preenchidas["TotalItem"] > 0]
                if linhas_validas.empty:
                    st.warning("⚠️ Insira ao menos um produto com valor maior que R$ 0,00.")
                elif len(linhas_validas) != len(linhas_preenchidas):
                    st.error("Há produtos com subtotal zerado ou inválido. Corrija todos antes de gravar a nota.")
                elif not linhas_validas["Categoria"].isin(LISTA_7_CATEGORIAS).all():
                    st.error("Revise as classificações dos produtos antes de gravar.")
                else:
                    # Só salva linhas identificadas e com valor positivo.
                    lista_salvar = linhas_validas[colunas_padrao].to_dict(orient="records")
                    total_salvar = float(linhas_validas["TotalItem"].sum())
                    try:
                        salvar_nota_e_lancar_dre(
                            mes_ref=mes_ativo,
                            razao_social=fornec_input.strip() or "Fornecedor não identificado",
                            cnpj=cnpj_input.strip() or "Não informado",
                            valor_total=total_salvar,
                            lista_produtos=lista_salvar,
                            data_nota=data_nota_escolhida,
                            numero_nota=numero_nota_input,
                            serie_nota=serie_nota_input,
                            modelo_nota=modelo_nota_input,
                            permitir_repetida=st.session_state.get("nota_origem_manual", False),
                            cadastrar_emitente=not st.session_state.get("nota_origem_manual", False),
                            dados_boleto=dados_boleto_nota,
                        )
                    except ValueError as erro:
                        st.error(f"Nota não lançada: {erro}")
                    except Exception:
                        st.error("Não foi possível gravar a nota. Os dados conferidos foram mantidos; tente novamente após verificar a conexão.")
                    else:
                        st.success(f"✅ {len(lista_salvar)} produto(s) lançados no DRE de {NOMES_MESES[mes_ativo]}!")
                        if dados_boleto_nota:
                            st.success("💳 Boleto cadastrado no controle de Boletos junto com a nota.")
                        if not st.session_state.get("nota_origem_manual", False):
                            st.info("🏢 Fornecedor identificado: cadastro automático realizado quando ainda não existia. Confira em Cadastro de Fornecedores (tipo inicial: Outros).")
                        if st.session_state.get("nome_nota_ativa"):
                            avancar_fila_notas()
                        else:
                            resetar_processamento_nota()
                        st.rerun()
        with col_canc:
            if st.button("❌ Descartar Nota", use_container_width=True):
                if st.session_state.get("nome_nota_ativa"):
                    avancar_fila_notas()
                else:
                    resetar_processamento_nota()
                st.rerun()

# ==============================================================================
# 3. ABA DE LANÇAMENTOS DO MÊS
# ==============================================================================
elif menu.startswith("📝 Lançamentos"):
    st.subheader(f"📝 Base de Lançamentos — {NOMES_MESES[mes_ativo]}")
    st.write("Esta tabela corresponde à base de lançamentos do mês.")
    df_lanc = obter_lancamentos_mes(mes_ativo)
    if df_lanc.empty:
        st.info(f"Nenhum lançamento registrado ainda para {NOMES_MESES[mes_ativo]}. Use o menu de escanear notas para alimentar.")
    else:
        df_show = df_lanc.copy()
        df_show["valor"] = df_show["valor"].apply(lambda x: f"R$ {x:,.2f}")
        df_show.rename(columns={
            "id": "ID", "data": "DATA", "fornecedor": "FORNECEDOR", "descricao": "DESCRIÇÃO",
            "valor": "VALOR", "dre": "DRE", "classificacao": "CLASSIFICAÇÃO", "detalhamento": "DETALHAMENTO",
        }, inplace=True)
        st.dataframe(df_show, use_container_width=True)

        st.markdown("---")
        st.subheader("🗑️ Excluir Lançamento Específico")
        c_sel, c_del = st.columns([2, 1])
        with c_sel:
            id_del = st.selectbox("Selecione o lançamento pelo ID:", df_lanc["id"].tolist())
        with c_del:
            confirmar_exclusao = st.checkbox(
                "Confirmo a exclusão deste lançamento",
                key=f"confirmar_exclusao_{mes_ativo}_{id_del}",
            )
            st.caption("A nota fiscal original será preservada. A exclusão altera os totais da DRE e pode afetar o CMV.")
            if st.button("Eliminar Lançamento", type="secondary", use_container_width=True,
                         disabled=not confirmar_exclusao):
                conn = conectar_db()
                try:
                    with conn.cursor() as cursor:
                        cursor.execute("DELETE FROM lancamentos_dre WHERE id = %s AND mes_referencia = %s",
                                       (int(id_del), mes_ativo))
                        removidos = cursor.rowcount
                    conn.commit()
                except Exception:
                    conn.rollback()
                    st.error("Não foi possível excluir o lançamento.")
                else:
                    if removidos:
                        st.warning(f"Lançamento #{id_del} removido do DRE. A nota original permanece no histórico.")
                    else:
                        st.info("O lançamento não foi encontrado neste mês.")
                    st.rerun()
                finally:
                    conn.close()

# ==============================================================================
# 4. ABA DE REGRAS INTELIGENTES
# ==============================================================================
elif menu.startswith("🧠 Regras"):
    st.subheader("🧠 Dicionário Inteligente de Classificações")
    st.write("Produtos memorizados pelas suas correções anteriores:")
    regras = carregar_regras()
    if regras:
        df_r = pd.DataFrame(list(regras.items()), columns=["Produto", "Categoria"]).sort_values("Produto")
        st.dataframe(df_r, use_container_width=True)
    else:
        st.info("Nenhuma regra personalizada ainda. Sempre que corrigir e salvar uma nota, a IA memoriza aqui.")


# ======================= INVENTÁRIO SUPABASE =======================
def listar_produtos_estoque():
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT id, codigo, produto, categoria, unidade, preco_unitario
                           FROM produtos_inventario WHERE ativo = TRUE ORDER BY produto, id""")
            return cur.fetchall()


def inventario_do_mes(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM inventarios WHERE mes_referencia=%s", (mes,))
            return cur.fetchone()


def quantidades_do_mes(mes):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT ii.produto_id, ii.quantidade FROM inventario_itens ii
                           JOIN inventarios i ON i.id=ii.inventario_id
                           WHERE i.mes_referencia=%s""", (mes,))
            return {int(i): float(q) for i, q in cur.fetchall()}


def cadastrar_produto_estoque(nome, unidade, categoria, preco, codigo=None):
    nome = nome.strip().upper()
    if not nome or not unidade.strip():
        raise ValueError("Informe nome e unidade do produto.")
    if preco < 0:
        raise ValueError("O preço não pode ser negativo.")
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT id FROM produtos_inventario
                           WHERE UPPER(TRIM(produto))=%s AND ativo=TRUE""", (nome,))
            if cur.fetchone():
                raise ValueError("Este produto já está cadastrado.")
            cur.execute("""INSERT INTO produtos_inventario
                           (codigo, produto, unidade, categoria, preco_unitario, ativo)
                           VALUES (%s,%s,%s,%s,%s,TRUE)""",
                        (codigo or None, nome, unidade.strip().upper(), categoria, preco))
        conn.commit()


def atualizar_precos_produtos(alteracoes):
    """Atualiza preços no cadastro; preserva quantidades e demais dados."""
    if not alteracoes:
        return 0
    with conectar_db() as conn:
        with conn.cursor() as cur:
            for produto_id, preco in alteracoes:
                if preco < 0:
                    raise ValueError("O preço unitário não pode ser negativo.")
                cur.execute("""UPDATE produtos_inventario SET preco_unitario=%s
                               WHERE id=%s AND ativo=TRUE""", (round(preco, 6), int(produto_id)))
                if cur.rowcount != 1:
                    raise ValueError(f"Produto {produto_id} não encontrado.")
        conn.commit()
    return len(alteracoes)


def interface_editar_precos():
    with st.expander("💲 Editar preços dos produtos", expanded=False):
        st.caption("Altere o preço unitário diretamente na tabela e clique em Salvar preços. "
                   "Os preços são do cadastro geral e afetam o valor das contagens que os utilizam.")
        produtos_preco = listar_produtos_estoque()
        if not produtos_preco:
            st.info("Nenhum produto cadastrado.")
            return
        dados = pd.DataFrame([{
            "ID": int(pid), "Produto": nome, "Unidade": unidade,
            "Categoria": categoria, "Preço unitário (R$)": float(preco or 0)
        } for pid, codigo, nome, categoria, unidade, preco in produtos_preco])
        st.caption(f"{len(dados)} produtos. Preços zerados: "
                   f"{int((dados['Preço unitário (R$)'] == 0).sum())}.")
        with st.form("form_editar_precos_produtos"):
            editado = st.data_editor(
                dados, hide_index=True, use_container_width=True, num_rows="fixed",
                disabled=["ID", "Produto", "Unidade", "Categoria"],
                column_config={
                    "ID": None,
                    "Preço unitário (R$)": st.column_config.NumberColumn(
                        "Preço unitário (R$)", min_value=0.0, step=0.01,
                        format="R$ %.2f", required=True)
                }, key="editor_precos_produtos"
            )
            confirmar = st.checkbox("Confirmo que revisei os preços alterados")
            salvar = st.form_submit_button("💾 Salvar preços alterados")
        if salvar:
            if not confirmar:
                st.warning("Marque a confirmação antes de salvar.")
                return
            originais = dict(zip(dados["ID"], dados["Preço unitário (R$)"]))
            alteracoes = []
            try:
                for _, linha in editado.iterrows():
                    pid = int(linha["ID"])
                    novo = float(linha["Preço unitário (R$)"])
                    if not pd.notna(novo) or novo < 0:
                        raise ValueError("Informe preços válidos e não negativos.")
                    if abs(novo - originais[pid]) > 0.0000001:
                        alteracoes.append((pid, novo))
                if not alteracoes:
                    st.info("Nenhum preço foi alterado.")
                    return
                quantidade = atualizar_precos_produtos(alteracoes)
                st.success(f"{quantidade} preço(s) atualizado(s) no Supabase!")
                st.rerun()
            except Exception as erro:
                st.error(f"Não foi possível salvar os preços: {erro}")


def excluir_produto_estoque(produto_id):
    """Desativa um produto sem apagar contagens históricas ou movimentações."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT produto, ativo FROM produtos_inventario WHERE id=%s FOR UPDATE", (produto_id,))
            registro = cur.fetchone()
            if not registro or not registro[1]:
                raise ValueError("Produto não encontrado ou já excluído.")
            cur.execute("SELECT EXISTS (SELECT 1 FROM inventario_itens WHERE produto_id=%s)", (produto_id,))
            possui_contagens = cur.fetchone()[0]
            cur.execute("SELECT EXISTS (SELECT 1 FROM movimentacoes_estoque WHERE produto_id=%s)", (produto_id,))
            possui_movimentacoes = cur.fetchone()[0]
            if possui_contagens or possui_movimentacoes:
                raise ValueError("Este produto já possui contagens ou movimentações. Para preservar o histórico, não é possível excluí-lo por esta tela.")
            cur.execute("UPDATE produtos_inventario SET ativo=FALSE WHERE id=%s", (produto_id,))
        conn.commit()


def excluir_todos_produtos_estoque():
    """Retira todos os produtos das listas ativas, preservando o histórico no banco."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE produtos_inventario SET ativo=FALSE WHERE ativo=TRUE")
            total = cur.rowcount
        conn.commit()
    return total


def interface_excluir_produto():
    with st.expander("🗑️ Excluir item cadastrado", expanded=False):
        produtos_exclusao = listar_produtos_estoque()
        if not produtos_exclusao:
            st.info("Não há produtos para excluir.")
            return
        opcoes = {int(p[0]): f"{p[2]} — {p[4]} (ID {p[0]})" for p in produtos_exclusao}
        escolhido = st.selectbox("Selecione o produto", options=list(opcoes),
                                 format_func=lambda pid: opcoes[pid], key="produto_para_excluir")
        st.warning("A exclusão retira o item das próximas contagens. Itens com histórico não podem ser excluídos por esta tela.")
        confirmar = st.checkbox("Confirmo que quero excluir este produto", key="confirmar_exclusao_produto")
        if st.button("🗑️ Excluir produto selecionado", disabled=not confirmar, key="btn_excluir_produto"):
            try:
                excluir_produto_estoque(escolhido)
                st.success("Produto excluído da lista de itens ativos.")
                st.rerun()
            except Exception as erro:
                st.error(f"Não foi possível excluir: {erro}")

        st.divider()
        st.markdown("**🗑️ Excluir todos os produtos de uma vez**")
        st.warning("Remove TODOS os produtos das listas de contagem e inventário, inclusive os que possuem histórico. Os registros anteriores ficam preservados no banco. Esta ação afeta todos os meses, não apenas o mês selecionado.")
        confirmacao = st.text_input('Para confirmar, digite EXCLUIR TUDO', key='confirmar_excluir_todos', placeholder='EXCLUIR TUDO')
        if st.button('🗑️ Excluir todos os itens', disabled=confirmacao.strip() != 'EXCLUIR TUDO', key='btn_excluir_todos', type='secondary'):
            try:
                total = excluir_todos_produtos_estoque()
                st.success(f'{total} produto(s) removido(s) das listas ativas. Histórico preservado.')
                st.rerun()
            except Exception as erro:
                st.error(f'Não foi possível excluir todos os produtos: {erro}')


def salvar_contagem_estoque(mes, quantidades):
    """Atualiza somente os itens informados, sem zerar produtos não exibidos."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO inventarios (mes_referencia, status)
                           VALUES (%s, 'ABERTO') ON CONFLICT (mes_referencia) DO NOTHING""", (mes,))
            cur.execute("SELECT id, status FROM inventarios WHERE mes_referencia=%s FOR UPDATE", (mes,))
            inv_id, status = cur.fetchone()
            if status != 'ABERTO':
                raise ValueError("Inventário fechado. Reabra-o antes de alterar a contagem.")
            for prod_id, qtd in quantidades.items():
                cur.execute("""INSERT INTO inventario_itens
                               (inventario_id, produto_id, quantidade, custo_unitario)
                               SELECT %s, id, %s, preco_unitario FROM produtos_inventario
                               WHERE id=%s AND ativo=TRUE
                               ON CONFLICT (inventario_id, produto_id)
                               DO UPDATE SET quantidade=EXCLUDED.quantidade,
                                             custo_unitario=EXCLUDED.custo_unitario""",
                            (inv_id, qtd, prod_id))
        conn.commit()


def produtos_sem_contagem(mes):
    """Lista produtos ativos sem quantidade registrada, sem alterar dados."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT p.id, p.produto
                FROM produtos_inventario p
                JOIN inventarios i ON i.mes_referencia=%s
                LEFT JOIN inventario_itens ii ON ii.inventario_id=i.id AND ii.produto_id=p.id
                WHERE p.ativo=TRUE AND p.categoria IN ('Demais Alimentos',
                    'Pratos da Campanha', 'Horte', 'Bebidas', 'Descartáveis')
                  AND ii.quantidade IS NULL
                ORDER BY p.produto""", (mes,))
            return cur.fetchall()


def fechar_com_zeros_confirmados(mes):
    """Preenche apenas quantidades ausentes em itens ativos de CMV e fecha atomicamente."""
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM inventarios WHERE mes_referencia=%s FOR UPDATE", (mes,))
            registro = cur.fetchone()
            if not registro or registro[1] != 'ABERTO':
                raise ValueError("O inventário precisa estar aberto para fechar.")
            inv_id = registro[0]
            cur.execute("""INSERT INTO inventario_itens
                (inventario_id, produto_id, quantidade, custo_unitario)
                SELECT %s, p.id, 0, p.preco_unitario
                FROM produtos_inventario p
                LEFT JOIN inventario_itens ii ON ii.inventario_id=%s AND ii.produto_id=p.id
                WHERE p.ativo=TRUE AND p.categoria IN
                  ('Demais Alimentos','Pratos da Campanha','Horte','Bebidas','Descartáveis')
                  AND ii.id IS NULL
                ON CONFLICT (inventario_id, produto_id) DO NOTHING""", (inv_id, inv_id))
            cur.execute("""UPDATE inventario_itens ii SET quantidade=0
                FROM produtos_inventario p
                WHERE ii.inventario_id=%s AND ii.produto_id=p.id
                  AND p.ativo=TRUE AND p.categoria IN
                  ('Demais Alimentos','Pratos da Campanha','Horte','Bebidas','Descartáveis')
                  AND ii.quantidade IS NULL""", (inv_id,))
            calcular_valor_inventario(cur, inv_id, mes)
            cur.execute("UPDATE inventarios SET status='FECHADO', fechado_em=NOW() WHERE id=%s", (inv_id,))
        conn.commit()


def fechar_ou_reabrir(mes, fechar):
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM inventarios WHERE mes_referencia=%s FOR UPDATE", (mes,))
            registro = cur.fetchone()
            if not registro:
                raise ValueError("Não há inventário cadastrado para este mês.")
            if fechar:
                # Confere contagem e custo dos itens ativos antes de permitir o fechamento.
                calcular_valor_inventario(cur, registro[0], mes)
            cur.execute("""UPDATE inventarios SET status=%s,
                           fechado_em=CASE WHEN %s THEN NOW() ELSE NULL END
                           WHERE mes_referencia=%s""",
                        ('FECHADO' if fechar else 'ABERTO', fechar, mes))
        conn.commit()


def sugerir_categoria_estoque(nome):
    """Sugestão por nome; sempre revisável pelo responsável."""
    n = str(nome).upper().strip()
    bebidas = ('COCA ', 'FANTA ', 'SPRITE', 'SCHWEPPES', 'ÁGUA CRYSTAL', 'AGUA CRYSTAL',
               'ÁGUA SABORIZADA', 'AGUA SABORIZADA', 'ICE TEA', 'SUCO ', 'CERVEJA ', 'VINHO ')
    limpeza = ('CLORO ', 'ALCOOL ', 'ÁLCOOL ', 'CIF ', 'SUMA ', 'REXONA SAB',
               'GALÃO ALCOOL', 'GALAO ALCOOL', 'PULVERISADOR', 'ESPONJA ',
               'SACO DE LIXO', 'PANO MULTIUSO', 'PAPEL TOALHA', 'PASTILHA AZUL', 'PASTILHA VERDE')
    descartaveis = ('REDE CABELO', 'AVENTAL DESCART', 'LUVA ', 'DEDEIRA', 'COPO DE PAPEL',
                    'SACO MASSA', 'KIT GARFO', 'TAÇA SUPORTE', 'TACA SUPORTE',
                    'CANUDO ', 'PAPEL DE HAMB', 'SACO TORRADA', 'GUARDANAPO',
                    'EMBALAGEM ', 'SACOLA ', 'SACO SPOLETO', 'SACO TALHER',
                    'LACRE ', 'PAPEL BANDEJA', 'TAMPA PARA ', 'POTE MOLHO',
                    'TOUCA BRANCA', 'BOBINA PICT')
    utensilios = ('PUMP BOMBONA', 'MANGA DE CONFEITEIRO', 'COLHER DE SOBREMESA',
                  'BOBINA PDV', 'BOBINA BALANÇA', 'BOBINA BALANCA', 'ETIQUETA DE VALIDADE',
                  'ROLO PACK FILM', 'PALITO SACHE')
    horte = ('ALHO PORO', 'ALHO PORÓ', 'BROCOLIS', 'BRÓCOLIS', 'CEBOLA', 'CEBOLINHA',
             'CENOURA', 'MANJERICÃO', 'MANJERICAO', 'SALSA', 'TOMATE', 'ABOBRINHA',
             'ALECRIN', 'ALFACE', 'ESPINAFRE', 'BERINGELA', 'SALVIA', 'SÁLVIA')
    uso_consumo = ('BOBINA PDV', 'BOBINA BALANÇA', 'BOBINA BALANCA', 'BOBINA PICOTADA',
                   'BOBINA PICT', 'ETIQUETA DE VALIDADE', 'ESPONJA ' , 'FILME PVC',
                   'ROLO PACK FILM', 'PAPEL DE ESCRITÓRIO', 'PAPEL DE ESCRITORIO',
                   'MATERIAL DE ESCRITÓRIO', 'MATERIAL DE ESCRITORIO', 'BORRIFADOR',
                   'REDE DE PROTEÇÃO', 'REDE DE PROTECAO', 'TOUCA DESCARTÁVEL',
                   'TOUCA DESCARTAVEL', 'LUVA LATEX', 'LUVA LÁTEX', 'MOP')
    if n.startswith(uso_consumo): return 'Materiais de Uso e Consumo'
    if n.startswith(bebidas): return 'Bebidas'
    if n.startswith(limpeza): return 'Limpeza'
    if n.startswith(descartaveis): return 'Descartáveis'
    if n.startswith(utensilios): return 'Utensílios'
    if n.startswith(horte): return 'Horte'
    return 'Demais Alimentos'


def interface_classificar_estoque():
    with st.expander('🏷️ Classificar produtos para o CMV', expanded=False):
        st.caption('Revise as sugestões antes de aplicar. O botão atualiza as categorias dos produtos ativos, sem alterar quantidades ou preços.')
        produtos_class = listar_produtos_estoque()
        if not produtos_class:
            st.info('Importe os produtos antes de classificá-los.')
            return
        categorias_validas = ['Não classificado'] + LISTA_CATEGORIAS_ESTOQUE
        linhas_class = []
        for pid, codigo, nome, categoria, unidade, preco in produtos_class:
            sugestao = sugerir_categoria_estoque(nome)
            linhas_class.append({'ID': int(pid), 'Produto': nome, 'Categoria atual': categoria or 'Não classificado',
                                 'Nova categoria': categoria if categoria in LISTA_CATEGORIAS_ESTOQUE else sugestao})
        df_class = pd.DataFrame(linhas_class)
        with st.form('form_classificacao_inventario'):
            revisado = st.data_editor(df_class, hide_index=True, use_container_width=True,
                                      disabled=['ID', 'Produto', 'Categoria atual'],
                                      column_config={'ID': None,
                                                     'Nova categoria': st.column_config.SelectboxColumn('Nova categoria', options=categorias_validas, required=True)},
                                      key='editor_classificacao_inventario')
            confirmado = st.checkbox('Revisei as categorias e autorizo a atualização em massa')
            if st.form_submit_button('💾 Salvar classificação de todos os produtos', type='primary'):
                if not confirmado:
                    st.warning('Marque a confirmação antes de salvar.')
                else:
                    try:
                        alteracoes = [(str(linha['Nova categoria']), int(linha['ID'])) for linha in revisado.to_dict('records')
                                      if linha['Nova categoria'] in LISTA_CATEGORIAS_ESTOQUE]
                        with conectar_db() as conn:
                            with conn.cursor() as cur:
                                cur.executemany('UPDATE produtos_inventario SET categoria=%s WHERE id=%s AND ativo=TRUE', alteracoes)
                            conn.commit()
                        st.success(f'{len(alteracoes)} produtos classificados!')
                        st.rerun()
                    except Exception as erro:
                        st.error(f'Não foi possível salvar: {erro}')


def importar_planilha_estoque(arquivo):
    """Importa A=produto, B=unidade, C=preço da planilha Spoleto."""
    df = pd.read_excel(arquivo, sheet_name=0, header=None, usecols="A:C")
    validos = []
    for linha in df.itertuples(index=False, name=None):
        nome, unidade, preco = linha
        if pd.isna(nome) or pd.isna(unidade):
            continue
        nome, unidade = str(nome).strip(), str(unidade).strip()
        valor = 0.0 if pd.isna(preco) or str(preco).strip() == "" else converter_numero_br(preco)
        if not nome or not unidade or unidade.lower() in ('r$', 'quant.') or (nome.upper() in ('PRODUTO', 'DESCRIÇÃO', 'ITEM') and unidade.lower() in ('unidade', 'unid')):
            continue
        if isinstance(preco, str) and preco.strip() and not re.search(r"\d", preco):
            continue
        if valor < 0:
            continue
        validos.append((nome.upper(), unidade.upper(), valor))
    if not validos:
        raise ValueError("Nenhum produto válido encontrado nas colunas A, B e C.")
    inseridos = 0
    ignorados = 0
    with conectar_db() as conn:
        with conn.cursor() as cur:
            for nome, unidade, preco in validos:
                cur.execute("SELECT id FROM produtos_inventario WHERE UPPER(TRIM(produto))=%s AND ativo=TRUE", (nome,))
                if cur.fetchone():
                    ignorados += 1
                    continue
                cur.execute("""INSERT INTO produtos_inventario
                               (produto, unidade, categoria, preco_unitario, ativo)
                               VALUES (%s,%s,%s,%s,TRUE)""", (nome, unidade, sugerir_categoria_estoque(nome), preco))
                inseridos += 1
        conn.commit()
    return inseridos, ignorados


def interface_cadastro_produto():
    with st.expander("➕ Adicionar novo item", expanded=False):
        with st.form("form_novo_produto_estoque", clear_on_submit=True):
            nome = st.text_input("Nome do produto")
            c1, c2 = st.columns(2)
            unidade = c1.selectbox("Unidade", ["UNIDADE", "KG", "G", "L", "ML", "CX", "PACOTE", "FARDO", "OUTRO"])
            preco_txt = c2.text_input("Preço unitário (R$)", value="0,00")
            categoria = st.selectbox("Categoria", ["Não classificado"] + LISTA_CATEGORIAS_ESTOQUE)
            if st.form_submit_button("Salvar novo produto", type="primary"):
                try:
                    cadastrar_produto_estoque(nome, unidade, categoria, converter_numero_br(preco_txt))
                    st.success("Produto cadastrado! Ele já aparece na contagem e no inventário.")
                    st.rerun()
                except Exception as erro:
                    st.error(f"Não foi possível cadastrar: {erro}")


# ======================= TELAS DE ESTOQUE =======================

# Catálogo eSupri 14/11/2026: somente referência de embalagem, sem escrita na DRE.
CATALOGO_ESUPRI_MOV = [('132103', 'TERMOMETRO TIPO ESPETO C/ CERTIFICADO', 'UN'), ('132107', 'MANGA DESC CONFEITO C/ 50 UNID', 'PT'), ('132115', 'LACRE P/ CHOCOLATE PCT 100 UNI', 'PT'), ('756994', 'ABRIDOR DE LATA INOX', 'UN'), ('756995', 'ACETO BALSAMICO GF 500ML (IMPORTADO)', 'UN'), ('757009', 'BARRA MAGNETICA 33CM - M13MKS', 'UN'), ('757022', 'PULVERIZADOR C/ BOMBA 500ML', 'UN'), ('757025', 'CACAROLA FUNDA 40CM 25 L', 'UN'), ('757040', 'SAPATO ATEND PRETO N40', 'PA'), ('757067', 'RASPADOR MASTER INOX 24672/185', 'UN'), ('757069', 'ESPONJA DUPLA FACE PT 10UN', 'PT'), ('757070', 'ETIQUETA VALIDADE TRIGO RL 2500UN', 'UN'), ('757073', 'FIBRA LIMP MULTIUSO VERDE 5UN', 'PCT'), ('757074', 'ROLO PACK FILME PVC 300MX29CM', 'UN'), ('757095', 'LUVA LATEX PAR AMARELA SOFT (IMPORTADO)', 'PT'), ('757107', 'MOEDOR DE PIMENTA REF104', 'UN'), ('757111', 'ORGANIZADOR TOMATE REF920 VISTA', 'UN'), ('757113', 'PA P/ LIXO CABO LONGO', 'UN'), ('757114', 'PALITO SH 2000UN (IMPORTADO)', 'CX'), ('757116', 'PANO MULTIUSO RL 28 CM X 300 M', 'RL'), ('757118', 'PAPEL PARA LASANHA 500UNI', 'PT'), ('757122', 'PEDRA AFIAR GRAO 120/240', 'UN'), ('757123', 'PEDRA REFRATARIA BEGE FORNO 35X32', 'UN'), ('757124', 'PEITO/BLANKET PERU 4X1,7KG', 'CX'), ('757126', 'PIMENTA PRETA GRAO - 500 GR (IMPORTADA)', 'PT'), ('757133', 'PRESUNTO COZ S/ CP GD 2X3,67KG', 'CX'), ('757136', 'RALADOR INOX 4 FACES 2202/327', 'UN'), ('757138', 'RECIPIENTE PLAST BOTELLA 762/40', 'UN'), ('757142', 'REFRESCO LARANJA 1KG', 'PT'), ('757147', 'RODO BORRACHA DUPLA 40CM', 'UN'), ('757151', 'SACO LIXO PRETO 100X200 LT', 'FD'), ('757152', 'SACO LIXO PRETO 100X40LT', 'FD'), ('757153', 'SACO LIXO PRETO 100X60LT', 'PT'), ('757157', 'SAL SH 2000 X 1G', 'CX'), ('757160', 'SACO LIXO PRETO 100X250LT', 'PT'), ('757173', 'TOUCA BRANCA DESC CX 100UNID', 'PT'), ('757176', 'VASSOURA NYLON NOVICA', 'UN'), ('757177', 'VASSOURA PARA BANCADA', 'UN'), ('757183', 'SAPATO ATEND PRETO N39', 'PA'), ('757184', 'BANDEJA ALIMENTO REF342', 'UN'), ('757223', 'TAMPA PLAST MASSA BCA250UN REF', 'CX'), ('757235', 'SAPATO ATEND PRETO N35', 'PA'), ('757236', 'SAPATO ATEND PRETO N36', 'PA'), ('757248', 'AZEITE BAGACO OLIVA 5LT (IMPORTADO)', 'UN'), ('757251', 'LINGUICA CALABRESA 2,5KG', 'PT'), ('757253', 'TABELA HIGIENIZACAO DAS MAOS', 'UN'), ('757263', 'ESCORREDOR MASSA 1/4 40CM', 'UN'), ('757268', 'FRIGIDEIRA INOX REF 62636/261 - SEM FUNDO TRIPLO', 'UN'), ('757269', 'CUBA INOX (FUNDA) 53X33 61051/060', 'UN'), ('757272', 'LIXEIRA PLAST C/ PEDAL 72L REF299', 'UN'), ('757279', 'RECIP PLAST VAC FREEZER 460/2', 'UN'), ('757280', 'ORGANIZADOR TOP STOCK REF 970', 'UN'), ('757281', 'RODO DE ALUMINIO IMPORTADO', 'UN'), ('757284', 'SACO LIXO PRETO 100X100LT', 'PT'), ('757307', 'PEGADOR GELO INGR 63800/610/11', 'UN'), ('757318', 'CANUDO MOLHO (B.CHAMPAG 61218)', 'UN'), ('757355', 'SAPATO ATEND PRETO N37', 'PA'), ('757443', 'ESPONJA FIBRACO 3M-5UN', 'PT'), ('757556', 'REFRESCO UVA 1KG', 'PT'), ('757604', 'SAPATO ATEND PRETO N38', 'PA'), ('757605', 'CANUDO PEQ (B.GELO-61219/140)', 'UN'), ('757748', 'QUEIJO GORGONZOLA (APROX 6 KG)', 'KG'), ('757751', 'SAL REFINADO 1KG', 'PT'), ('757765', 'FACA INOX 26CM REF 24609/080', 'UN'), ('757884', 'PA PARA GELO INOX 2202/362', 'UN'), ('757886', 'ACENDEDOR DE GAS', 'UN'), ('757903', 'JARRA GRADUADA 1LT REF 202 (IMPORTADO)', 'UN'), ('757979', 'LIXEIRA PLAST C/ PEDAL 36 L REF298/01', 'UN'), ('758152', 'ORGANIZADOR P/ PANE REF 955', 'UN'), ('758289', 'GN 1/6 TRANSP 64CW135 - 10CM/1,5L (IMPORTADO)', 'UN'), ('758290', 'GN 1/9 TRANSP 94CW135 - 10 CM/0,85L (IMPORTADO)', 'UN'), ('758293', 'TAMPA GN 1/9 BRANCA 90PPCWSC438 (IMPORTADO)', 'UN'), ('758310', 'CORTADOR DE BAG VERMELHO', 'UN'), ('758319', 'ESCORREDOR DE MASSA RETAGUARDA', 'UN'), ('758321', 'BOBINA BALANCA FILIZOLA RL 697 UND', 'RL'), ('758386', 'SAPATO ATEND PRETO N41', 'PA'), ('758387', 'SAPATO ATEND PRETO N42', 'PA'), ('758388', 'SAPATO ATEND PRETO N43', 'PA'), ('758389', 'SAPATO ATEND PRETO N34', 'PA'), ('758390', 'BOBINA BALANCA TOLEDO RL 697 UND', 'RL'), ('758410', 'SAL GROSSO 1KG', 'PT'), ('758430', 'BOBINA PICOTADA 30X40 500 UND', 'PT'), ('758431', 'VINHO BCO CHARDONAY 24X187,5ML (IMPORTADO)', 'CX'), ('758432', 'VINHO TTO MERLOT 24X187,5ML (IMPORTADO)', 'CX'), ('758439', 'PUMP BOMBONA 5L BR800029042', 'UN'), ('758445', 'LUVA LATEX PAR VERDE SOFT LIMP', 'UN'), ('758448', 'TERMOMETRO INFRAV CALIBRADO UN', 'UN'), ('758451', 'AVENTAL DESCARTAVEL 100UN', 'PT'), ('758473', 'REFIL RODO IMPORTADO', 'UN'), ('758487', 'FITA MEDICAO CLORO CX 6UNID BR800001000 (IMPORTADO)', 'CX'), ('758509', 'PAPEL TOALHA 20,3X20 1000UN', 'PT'), ('758528', 'COLHER SOB INDIV PRETO CX 1000', 'CX'), ('758529', 'KIT GARFO FACA PRETO 150 UND', 'CX'), ('758530', 'KIT GARFO COLHER PRETO 150UN GNC', 'CX'), ('758532', 'REFRESCO MARACUJA 1KG', 'PT'), ('758538', 'CESTA TEFLON 215X280 MM', 'UN'), ('758539', 'LUVA PROCEDIMENTO MOLHOS CA:16460', 'UN'), ('758559', 'BOWL INOX PARA SALADA 26CM', 'UN'), ('758561', 'SAPATO ATEND PRETO N44', 'PA'), ('758562', 'SAPATO ATEND PRETO N45', 'PA'), ('758564', 'TAMPA GN 1/6 BRANCA 60PPCWSC438 (IMPORTADO)', 'UN'), ('758572', 'TAMPA CN 1/2 TRANSP FLIP TOP 20CWL135 (IMPORTADO)', 'UN'), ('758573', 'DRENO 1/2 TRANSP 20CWD135 (IMPORTADO)', 'UN'), ('758574', 'ORGANIZADOR PARA CARNES GRANDE GN 1/2 REF 24CW135', 'UN'), ('758578', 'POLVILHADOR AMAR REF 96SKRC135 UNID', 'UN'), ('758579', 'DRENO 1/3 TRANSP 30CWD135 (IMPORTADO)', 'UN'), ('758584', 'GN 1/3 TRANSP 34CW135 - 10CM / 3,6L (IMPORTADO)', 'UN'), ('760063', 'GNOCCHI CONGELADO 24X0,22G/5,4KG', 'CX'), ('760105', 'LASAGNA BOLOGNESA MAIOR CONG 4X6X340G', 'CX'), ('790177', 'PORTA QUEIJO RALADO (GERGELIM) 1604/000', 'UN'), ('790307', 'GARRAFA MOLHOS FIFO 710ML (IMPORTADO) FFFIFOCB24', 'UN'), ('758608', 'TAMPA GN 1/3 TRANSP PEGADOR 30CWCH135 (IMPORTADO)', 'CX'), ('758625', 'KAY OVEN CLEAN 1L', 'BD'), ('758629', 'FIBRA AZUL SCOTCH BRITE 1 UN', 'CX'), ('758628', 'TACA E SUPORTE CRISTAL CS 50UN', 'CX'), ('758635', 'CONTRA FILETTO / CTR FILE 12X5X180GR /10,80 KG', 'CX'), ('758676', 'CONCHA INOX - CABO RETO 59ML', 'UND'), ('758644', 'BANDEJA PLASTICA PRETA 49X28CM', 'UN'), ('758667', 'PRATO FUNDO C/ABA BAMB SPOL 23/12UN', 'CX'), ('758668', 'PRATO QUAD SOB NOVA ARTE 12 UN 19,5 CM', 'CX'), ('758670', 'PRATO BASE POLPETONE NOVA ARTE 860226', 'CX'), ('758672', 'TRAVESSA QUAD MASSA MAMMA GRATINAR CX 6 UND', 'CX'), ('758673', 'TRAV.QUADR LASAGNA E POLPETONE 12 UND-54282', 'CX'), ('758688', 'GN DE INOX 1 1X 65 MM PERFURADA GN 11', 'UN'), ('758691', 'TABUA PLAST CORTE CARNE 30X60 AMARELA', 'UN'), ('758649', 'PAPEL BANDEJA SPOL PCT 1000 UND', 'CX'), ('758677', 'FILE DE FRANGO CONG CX 12 X 1 KG / 12KG', 'CX'), ('758701', 'MOLHEIRA ELIPSE PRETA C/TAMPA 750ML CX 12', 'CX'), ('758746', 'UVAS PASSAS PRETAS S/SEMENTES 500GR', 'UN'), ('758711', 'ESPATULA SILICONE APRECIATTA 25781/100', 'UN'), ('758145', 'MOLHO POMODORO CONG CX 6X1,2KG / 7,2KG', 'CX'), ('757006', 'AZEITE OLIVA VD 12X500ML IMPORTADO MCI', 'CX'), ('760120', 'MOLHO NOVO BRANCO CONG CX 6X1,2KG /7,2 KG', 'CX'), ('757026', 'CAFE A VACUO - 500GR', 'CX'), ('760124', 'MOLHO DE QUEIJO CONG 6X1,2KG /7,2 KG', 'CX'), ('758763', 'QJ PARMESAO PECA (APROX 6KG)', 'KG'), ('758719', 'CACAROLA RASA ACO INOX 53/241', 'UN'), ('758731', 'CUBA ACO INOX 1/1 20MM S/ALCA 61051/020', 'UN'), ('758723', 'FACA LEGUMES INOX 3 PROFISSIONAL', 'UN'), ('758729', 'FACA CARNE INOX 8 PROFISSIONAL 24609/088', 'UND'), ('758721', 'PINCEL SILICONE 27,5X 4,5 CM PRETO', 'UN'), ('758525', 'BACON IN NATURA CUBOS CX 2X2KG SPOLETO', 'CX'), ('758775', 'POLPETONE DE CARNE CX 38X130G', 'CX'), ('757011', 'ALCOOL LIQUIDO 70GL CX 12X1LT', 'CX'), ('790471', 'NUTELLA FD 6X650GR IMPORTADO', 'CX'), ('760130', 'RAVIOLI DE CARNE CONGELADO 24X0,200GR / 4,8KG', 'CX'), ('758786', 'PRATO COUPLE SPOL CX 12 UNID', 'CX'), ('758788', 'ARROZ CARNAROLI 10X1KG IMPORTADO', 'CX'), ('500036', 'VINHO TINTO SECO 1,48L', 'CX'), ('500068', 'PASSADOR CHINOY 21CM', 'UN'), ('758812', 'OREGANO PCT 250GR IMPORTADO', 'PCT'), ('758416', 'SUMA CALC D5 5L BR002390', 'BB'), ('758844', 'BICO DOSADOR ACO INOX PCT 1UND', 'UND'), ('760164', 'MOLHO CEASER CONG 6X0,5KG - 3KG', 'CX'), ('758887', 'TACHO DEC N 06', 'UN'), ('758896', 'CREMA DI ACETO BALSAMICO GF 250ML (IMPORTADO)', 'GF'), ('758910', 'TAMPA MOLHEIRA ELIPSE CX 12 UNID - MET 3870T', 'CX'), ('758911', 'PIMENTA CALABRESA FL. 250 GRS IMPORTADO', 'PT'), ('760188', 'RAVIOLI QUEIJO E PRESUNTO CONG 24X0,2KG - 4,8KG', 'CX'), ('758937', 'PASTILHA FORNO DE CONSERVACAO BALDE C/ 150 UNDS (IMPORTADO)', 'BD'), ('758938', 'BORRACHA FORNO XS UND (IMPORTADO)', 'UN'), ('758951', 'RALADOR INOX IMPORTADO', 'UND'), ('758954', 'CANUDO PAPEL EMBAL CX/ 3000', 'CX'), ('758972', 'PEITO FRANGO GRELHADO CONG 2,5KG', 'PCT'), ('758976', 'EMB PLAST P/ MASSA MAMMA 250 UN REF 042', 'CX'), ('758990', 'MILHO VERDE 24X170G /4,08 KG', 'CX'), ('759045', 'LIVRO AVANTI SPOLETO', 'UND'), ('758992', 'TAMPA PARA TACHO DEC N06', 'UN'), ('759052', 'FILE DE FRANGO CONG CX 7 X 12 X 120 G (10,08 KG)', 'CX'), ('759066', 'PORTA BEBIDAS FARDO C/ 50', 'FD'), ('759059', 'LACRE SACO TORRADA SPOL ROL C/ 2000 UNID', 'UND'), ('759061', 'TABUA POLIE CORTE 15X30X50 BRANCA', 'UN'), ('759062', 'TABUA POLIE CORTE 15X30X50 AZUL', 'UN'), ('759063', 'TABUA POLIE CORTE 15X30X50 VERMELHA', 'UN'), ('759064', 'TABUA POLIE CORTE 15X30X50 VERDE', 'UND'), ('759065', 'TABUA POLIE CORTE 15X30X50 AMARELA', 'UND'), ('759100', 'CREMEIRA ALUMINIO 300ML', 'UND'), ('759103', 'RICOTA DE BUFALA PCT 4X320G', 'PT'), ('759117', 'ORGANIZADOR REF. 70800', 'UN'), ('759122', 'GALAO ALCOOL GEL 5L', 'GL'), ('759125', 'PALHA ITALIANA CONG CX 28 X 0,065G / 1,82KG', 'CX'), ('759137', 'REDE PARA CABELO PCT 10 UN', 'PCT'), ('759140', 'PAPEL HAMBURGUER 35X35 SPOL PT 400 FLS', 'PT'), ('500229', 'CASTANHA DE CAJU 200 G TORRADA', 'PCT'), ('500237', 'VINHO BRANCO GF 1,47L', 'GF'), ('760257', 'COGUMELO ASSADO CONG 8X0,5KG - 4,0KG', 'CX'), ('759188', 'MANTEIGA SEM SAL 12X200GR', 'CX'), ('760270', 'RAVIOLI DE RICOTA CONG 24X0,200G / 4,8KG', 'CX'), ('760274', 'RAVIOLI DE MUSSARELA DE BUFALA CONG 24X0,200 - 4,8 KG', 'CX'), ('759195', 'LUVA VINILFLEX S/PO PRETA (GG) PCT 100UN', 'PT'), ('759201', 'PAS FORNO DETER C/150 VERDE 5601535 IMPORTADO', 'BD'), ('759202', 'CAIXA INTERNA FORNO 450G 200UND', 'CX'), ('759207', 'LUVA VINILFLEX S/PO (G) PCT 100UN', 'CX'), ('759215', 'IMA 4,5X4,5CM PCT C/24 - GNOCCHI DO BEM 2021', 'PCT'), ('759234', 'EMBALAGEM FOCACCIA MENOR PCT C/ 50 UND', 'PCT'), ('760294', 'MOLHO AL MARE CONG 25X150G - 3,75 KG', 'CX'), ('760295', 'MOLHO CARBONARA CONG 25X150G - 3,75 KG', 'CX'), ('760296', 'MOLHO ALFREDO CONG 25X150G - 3,75 KG', 'CX'), ('500266', 'PUDIM LEITE CONDENSADO 8 X 100G', 'CX'), ('759250', 'CHAPEU DO PICCOLO PAPEL - PT 50 UND (BONIFICADO)', 'PT'), ('780190', 'DEDEIRAS LATEX PT 50 UM TAM 4', 'PCT'), ('760322', 'MOLHO MOSTARDA E MEL 10X0,3KG - 3KG', 'CX'), ('759278', 'SACO TORRADA BG KNT 32X14 PCT 1000 UND', 'PT'), ('759276', 'CORACAO DE ALCATRA MATURATTA APROX 9 A 20 KGS CONG', 'KG'), ('759283', 'AVENTAL JEANS SPOLETO', 'UN'), ('759284', 'BOINA RISCA DE GIZ SPOLETO', 'UN'), ('759292', 'FILE DE FRANGO CONG CX 6X16 X 120 G', 'CX'), ('759299', 'SACO TALHER PAPEL SPOL 15CM CX 1000 UND', 'CX'), ('400030', 'LACRE TRIGO RL 2000UN', 'RL'), ('757285', 'SACO TRANSP MASSA 20X25 1000 UND VDP', 'PT'), ('760350', 'CAMARAO 51/60 PEDOFF PT 2KG (140/165 UN/KG)', 'PT'), ('759418', 'PALMITO PICADO 10X1,080KG / 10,8KG', 'CX'), ('759424', 'DOLMA SPOLETO P', 'UN'), ('759425', 'DOLMA SPOLETO M', 'UN'), ('759426', 'DOLMA SPOLETO G', 'UN'), ('758797', 'FACA CHURRASCO BUZIOS CX 12 UND (29812/065)', 'CX'), ('758798', 'GARFO MESA BUZIOS CX 12 UND (29812/066)', 'CX'), ('759444', 'OVO CODORNA CONSERVA 15X900G / 13,5KG', 'CX'), ('760381', 'PIZZA BALCAO 24 CM MUCARELA CONG 10X0,360KG -3,600 KG', 'CX'), ('760382', 'PIZZA BALCAO 24 CM CALABRESA CONG 10X0,400 KG - 4,000KG', 'CX'), ('759500', 'QUEIJO MUSSARELA TERRA VIVA PC 4KG', 'PC'), ('759507', 'COLHER MESA BUZIOS SPOL CX 12 UND (29812/067)', 'CX'), ('759511', 'DOLMA CAIXA FEMININO P', 'UN'), ('759512', 'DOLMA CAIXA MASCULINO P', 'UN'), ('759515', 'DOLMA CAIXA FEMININO M', 'UN'), ('759516', 'DOLMA CAIXA MASCULINO M', 'UN'), ('759517', 'DOLMA CAIXA FEMININO G', 'UN'), ('759518', 'DOLMA CAIXA MASCULINO G', 'UN'), ('759521', 'REQUEIJAO CULINARIO CX 4X1,5 KG', 'CX'), ('759651', 'FRIGIDEIRA PROFESSIONAL ACO FUNDO TRIPLO 26CM 2,2L', 'UN'), ('759655', 'CAIXA DE PIZZA COM ARTE SPOL BALCAO 25CM PT 50UND', 'CX'), ('759663', 'CIF DESENGORDURANTE CONCENTRADO 5L', 'BB'), ('759664', 'CIF DESINCRUSTANTE 5L', 'BD'), ('759665', 'CIF DESINFETANTE HORTIFRUTI 1L', 'BB'), ('759667', 'CIF DET LAVAGEM MEC DE LOUCAS 5L', 'BB'), ('759668', 'CIF DETERGENTE LIQ CONCENTRADO SEM PERFUME 7L', 'BB'), ('759669', 'CIF SECANTE LAVAGEM MEC DE LOUCAS 5L', 'BB'), ('759672', 'REXONA SAB LIQ ANTIBACTERIANO CIF SEM PERFUME 2L', 'BB'), ('759678', 'OVO INT CAGE FREE DESIDRATADO EM PO 720G', 'UND'), ('759689', 'CORTADOR P/ PIZZA 10 INOX CABO PP BRANCO 23CM (IMPORTADO)', 'UN'), ('759691', 'DISPENSER P ALCOOL EM GEL E SABONETE LIQUIDO', 'UN'), ('759706', 'SPRAY GATILHO PARA PULVERIZADOR', 'UND'), ('759707', 'PULVERIZADOR COM SPRAY 1L', 'UND'), ('759708', 'VALVULA PUMP PROFISSIONAL 30ML P/ GL 5L', 'UND'), ('759710', 'FRASCO 1L C/ TAMPA PUSH', 'UND'), ('759734', 'PAPEL MANTEIGA RL 30CM X 5CM 36UN', 'RL'), ('759744', 'PEGADOR CABO LONGO INOX PARA FORNO 28CM (3510)', 'UN'), ('759747', 'SPOLATE CHOCOLATE CONG CX 14X32G', 'CX'), ('759749', 'GUARDANAPO PAPEL EMB SPOL 15X30 C/2000 VERSATILLE', 'CX'), ('759752', 'CIF ULTRA BRANQ ALCAL CLORADO 5L', 'BB'), ('759753', 'CANECA DOSADORA PLASTICA', 'UN'), ('759772', 'BICO PERLE 09 PCT 3UN (IMPORTADO)', 'PCT'), ('759773', 'MATRIZ PEQUENA PCT 2UN (IMPORTADO)', 'PT'), ('759774', 'ESCOVINHAS DE LIMPEZA PCT 2UN (IMPORTADO)', 'PCT'), ('759776', 'OLEO DE SOJA LIVRE CX 20 X 900ML / 18L', 'CX'), ('760428', 'MOLHO PESTO CONG CX 6X500G / 3KG', 'CX'), ('780433', 'CIF DESINFETANTE LAVANDA BB 5L', 'BB'), ('759783', 'MUSSARELA BUFALA 6X250G (CEREJINHA 0,010G)', 'CX'), ('759791', 'BACON ASSADO EM CUBOS CONG CX 4 X 1KG / 4KG', 'CX'), ('759793', 'QJ PARMESAO SACHE VIGOR CX 100X10G', 'CX'), ('759815', 'TAMPA PLAST EMB SPOL GLITTER CX 250UN', 'CX'), ('759828', 'EMB PLAST P/ MASSA CAMPANHA NATAL 250UN REF 041 / 850ML', 'CX'), ('759832', 'PEITO FRANGO COZ DESF CONG CX 2 X 2 KG / 4KG', 'CX'), ('759845', 'MAC PENNE INTEGRAL TRAF BRONZO CX 12X500G / 6KG IMPORTADO', 'CX'), ('759863', 'AZEITE DE OLIVA TRUFA NEGRA 250ML (IMPORTADO)', 'UN'), ('759865', 'AZEITONA PRETA FATIADA CX 6 X 2KG / 12KG (IMPORTADO)', 'CX'), ('759868', 'ALHO INTEIRO DESC CONG CX 5X 1,1KG / 5,5KG', 'CX'), ('759870', 'COPO PAPEL SPOL NOVA ARTE 2026 CX 2000 X 300ML', 'CX'), ('759871', 'ACUCAR LIVRE FD 10KG', 'FD'), ('760445', 'MOLHO BOLOGNESA CONG CX 6 X 1,2 KG / 7,2KG', 'CX'), ('759916', 'SACO SPOL NOVA ARTE 2026 PT 100UN', 'PT'), ('759922', 'COSTELA BOVINA DESFIADA S/ CALDO CX 10 X 1KG / 10KG', 'CX'), ('759956', 'MAC SPAGUETTI BRONZO SPOL CX 4 X 3KG / 12KG (IMPORTADO)', 'CX'), ('759957', 'MAC PENNE BRONZO SPOL CX 4 X 3KG / 12KG (IMPORTADO)', 'CX'), ('759958', 'MAC FETTUCCINE BRONZO SPOL CX 4 X 3KG / 12KG (IMPORTADO)', 'CX'), ('759959', 'MAC FARFALLE BRONZO SPOL CX 4 X 3KG / 12KG (IMPORTADO)', 'CX'), ('760458', 'LASAGNA DE QUEIJOS CONG CX 6 X 4 X 320G / 7,68KG', 'CX'), ('770008', 'CAMARAO 61/70 PED COZ IQF PT 2KG (134/198 UN/KG)', 'PT'), ('770037', 'COLHER PEQ TRAMONTINA REF 63917/070', 'UN'), ('770044', 'BOBINA PDV TERM 80X100M CX 12UN SPOL', 'CX'), ('770045', 'BOBINA PDV TERM 80X100M CX 12UN BRANCA', 'CX'), ('770056', 'DOVE SABONETE CIF LIQUIDO ORIGINAL 2L', 'BB')]

def normalizar_nome_mov(valor):
    import unicodedata
    valor = unicodedata.normalize("NFKD", str(valor or "").upper())
    return " ".join("".join(c for c in valor if not unicodedata.combining(c)).split())

def conversao_catalogo_mov(descricao, unidade):
    """Conversão conservadora: só converte embalagem com fator explícito e confiável."""
    import re
    s = normalizar_nome_mov(descricao).replace(',', '.')
    if unidade != 'CX':
        return None
    # Ex.: CX 6X1,2KG /7,2KG ou CX 6X500G / 3KG.
    m = re.search(r'\b(?:CX\s*)?(\d+)\s*X\s*(\d+(?:\.\d+)?)\s*(KG|G|ML|L|LT)\b', s)
    if not m:
        return None
    bags = int(m.group(1)); volume = float(m.group(2)); medida = m.group(3)
    if bags < 1 or bags > 10000:
        return None
    if medida == 'G':
        volume /= 1000; medida = 'KG'
    elif medida == 'ML':
        volume /= 1000; medida = 'L'
    elif medida == 'LT':
        medida = 'L'
    return bags, round(bags * volume, 6), medida

def identificar_catalogo_mov(nome):
    """Exige correspondência exata do código ou descrição, sem aproximação arriscada."""
    chave = normalizar_nome_mov(nome)
    codigo = re.search(r'\b\d{6}\b', chave)
    if codigo:
        achados = [p for p in CATALOGO_ESUPRI_MOV if p[0] == codigo.group()]
        if len(achados) == 1:
            return achados[0]
    achados = [p for p in CATALOGO_ESUPRI_MOV if normalizar_nome_mov(p[1]) == chave]
    return achados[0] if len(achados) == 1 else None

if menu == "📋 Contagem de Estoque":
    st.subheader(f"📋 Contagem de Estoque — {NOMES_MESES[mes_ativo]}")
    st.caption("Preencha apenas as quantidades. Deixe vazio o que ainda não contou; digite 0 para registrar estoque zerado.")
    interface_cadastro_produto()
    interface_excluir_produto()
    inv = inventario_do_mes(mes_ativo)
    fechado = bool(inv and inv[1] == 'FECHADO')
    if fechado:
        st.warning("🔒 Este inventário está fechado. A contagem não pode ser alterada.")
    if "resultado_importacao_estoque" in st.session_state:
        st.success(st.session_state.pop("resultado_importacao_estoque"))
    produtos = listar_produtos_estoque()
    if not produtos:
        st.info("Nenhum produto cadastrado. Use 'Adicionar novo item' ou importe a planilha na aba Inventário e Produtos.")
    else:
        busca = st.text_input("🔎 Pesquisar produto", placeholder="Digite parte do nome")
        exibidos = [p for p in produtos if busca.casefold() in str(p[2]).casefold()]
        quantidades_atuais = quantidades_do_mes(mes_ativo)
        st.caption(f"{len(exibidos)} produto(s) exibido(s). A unidade de medida vem do cadastro de cada produto; quantidades já salvas aparecem preenchidas.")
        st.info("📏 Confira a coluna **Unidade de medida** antes de digitar a quantidade. Se estiver incorreta, ajuste o cadastro do produto em **Inventário e Produtos**.\n\n💾 As edições ficam em rascunho durante a contagem. Clique em **Salvar contagem agora** quando quiser. O salvamento automático tenta gravar as alterações a cada 5 minutos enquanto esta página permanecer conectada.")

        @st.fragment(run_every="300s")
        def editor_contagem_com_salvamento():
            # O rascunho fica na sessão; só gravamos diferenças, nunca linhas vazias.
            quantidades_atuais = quantidades_do_mes(mes_ativo)
            chave_versao = f"contagem_versao_{mes_ativo}"
            chave_editor = f"contagem_lote_{mes_ativo}_{hashlib.sha256(busca.encode()).hexdigest()[:12]}_{st.session_state.get(chave_versao, 0)}"
            chave_relogio = f"contagem_ultimo_salvamento_{mes_ativo}"
            if chave_relogio not in st.session_state:
                st.session_state[chave_relogio] = time.monotonic()
            df = pd.DataFrame([{
                "ID": p[0], "PRODUTO": p[2], "UNIDADE DE MEDIDA": str(p[4] or "NÃO DEFINIDA").upper(),
                "QUANTIDADE": (formatar_numero_br(quantidades_atuais[p[0]]) if p[0] in quantidades_atuais else "")
            } for p in exibidos])
            editado = st.data_editor(
                df, hide_index=True, use_container_width=True, num_rows="fixed",
                disabled=["ID", "PRODUTO", "UNIDADE DE MEDIDA", "QUANTIDADE"] if fechado else ["ID", "PRODUTO", "UNIDADE DE MEDIDA"],
                key=chave_editor,
                column_config={"ID": None, "PRODUTO": st.column_config.TextColumn("Produto"),
                               "UNIDADE DE MEDIDA": st.column_config.TextColumn("Unidade de medida", width="medium", help="Unidade cadastrada no produto (KG, L, UNIDADE, CX, MAÇO etc.)."),
                               "QUANTIDADE": st.column_config.TextColumn("Quantidade (ex.: 2,5)", width="medium")},
            )
            if fechado:
                return
            mudancas, erros = {}, []
            for linha in editado.to_dict("records"):
                entrada = str(linha["QUANTIDADE"] or "").strip()
                if not entrada:
                    continue  # Vazio não apaga contagens anteriores.
                if not re.fullmatch(r"[0-9., ]+", entrada):
                    erros.append(f"{linha['PRODUTO']}: quantidade inválida ({entrada})")
                    continue
                numero = converter_numero_br(entrada)
                if not math.isfinite(numero) or numero < 0:
                    erros.append(f"{linha['PRODUTO']}: quantidade inválida ({entrada})")
                    continue
                identificador = int(linha["ID"])
                atual = quantidades_atuais.get(identificador)
                if atual is None or abs(float(atual) - numero) > 0.000001:
                    mudancas[identificador] = numero
            st.caption(f"{len(mudancas)} alteração(ões) ainda não salva(s).")
            manual = st.button("💾 Salvar contagem agora", type="primary", key=f"salvar_lote_{mes_ativo}")
            automatico = bool(mudancas) and time.monotonic() - st.session_state[chave_relogio] >= 300
            if erros:
                st.error("Revise antes de salvar: " + "; ".join(erros[:5]))
            elif mudancas and (manual or automatico):
                try:
                    salvar_contagem_estoque(mes_ativo, mudancas)
                    st.session_state[chave_relogio] = time.monotonic()
                    st.success(f"✅ {len(mudancas)} quantidade(s) salvas {'manualmente' if manual else 'automaticamente'} no Supabase.")
                    # Limpa o estado do editor somente após o sucesso, para não reaplicar edições antigas.
                    st.session_state[chave_versao] = st.session_state.get(chave_versao, 0) + 1
                    st.rerun(scope="fragment")
                except Exception as erro:
                    st.error(f"Falha ao salvar; mantenha esta página aberta e tente novamente: {erro}")
            elif manual:
                st.info("Nenhuma alteração pendente para salvar.")

        editor_contagem_com_salvamento()
        st.caption("Atenção: o salvamento automático depende de a página permanecer aberta e conectada. Para evitar perdas por desconexão, use 'Salvar contagem agora' periodicamente. Confirme a célula com Enter antes de salvar.")

elif menu == "📦 Movimentação de Produtos":
    st.subheader(f"📦 Movimentação de Produtos — {NOMES_MESES[mes_ativo]}")
    st.caption("Entradas obtidas dos itens das notas fiscais salvas. A quantidade comprada não é necessariamente a quantidade consumida.")
    with conectar_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, razao_social, itens_json FROM notas WHERE mes_referencia=%s ORDER BY id", (mes_ativo,))
            notas_mov = cur.fetchall()
    def _unidade_mov(u):
        u = str(u or "").strip().upper().replace(".", "")
        return {"KG":"KG", "KILO":"KG", "QUILO":"KG", "KILOGRAMA":"KG", "KILOGRAMAS":"KG",
                "G":"G", "GR":"G", "GRAMA":"G", "GRAMAS":"G", "L":"L", "LT":"L", "LITRO":"L",
                "LITROS":"L", "ML":"ML", "CX":"CX", "CAIXA":"CX", "CAIXAS":"CX",
                "UN":"UN", "UND":"UN", "UNIDADE":"UN", "UNIDADES":"UN", "PC":"UN",
                "PCT":"PCT", "PACOTE":"PCT", "MACO":"MAÇO", "MAÇO":"MAÇO"}.get(u, u or "NÃO INFORMADA")
    import unicodedata
    def _chave_produto_mov(nome):
        nome = unicodedata.normalize("NFKD", str(nome or "").upper())
        nome = "".join(c for c in nome if not unicodedata.combining(c))
        return " ".join(nome.split())
    # Ajustes independentes das notas fiscais e da DRE.
    try:
        with conectar_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""CREATE TABLE IF NOT EXISTS ajustes_movimentacao_spoleto (
                    mes TEXT NOT NULL, nota_id TEXT NOT NULL, item_indice INTEGER NOT NULL,
                    produto TEXT, fornecedor TEXT, categoria TEXT, quantidade DOUBLE PRECISION,
                    unidade TEXT, grupo_origem TEXT, fator_conversao DOUBLE PRECISION,
                    unidade_conversao TEXT, valor_total NUMERIC(15,2), atualizado_em TIMESTAMPTZ DEFAULT NOW(),
                    PRIMARY KEY (mes, nota_id, item_indice))""")
                # Equivalências independentes das notas e dos lançamentos financeiros.
                cur.execute("""CREATE TABLE IF NOT EXISTS equivalencias_produtos_mov_spoleto (
                    chave_original TEXT PRIMARY KEY,
                    nome_padrao TEXT NOT NULL,
                    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )""")
                cur.execute("ALTER TABLE ajustes_movimentacao_spoleto ADD COLUMN IF NOT EXISTS valor_total NUMERIC(15,2)")
                cur.execute("""SELECT nota_id, item_indice, produto, fornecedor, categoria, quantidade,
                           unidade, grupo_origem, fator_conversao, unidade_conversao, valor_total
                           FROM ajustes_movimentacao_spoleto WHERE mes=%s""", (mes_ativo,))
                ajustes_mov = {(str(r[0]), int(r[1])): r[2:] for r in cur.fetchall()}
                cur.execute("SELECT chave_original, nome_padrao FROM equivalencias_produtos_mov_spoleto")
                equivalencias_mov = {str(chave): str(padrao) for chave, padrao in cur.fetchall()}

    except Exception as erro_mov:
        st.error(f"Não foi possível preparar os ajustes de movimentação: {erro_mov}")
        st.stop()
    registros, pendencias = [], []
    for nota_id, fornecedor_nota, itens_json in notas_mov:
        try:
            itens = json.loads(itens_json) if isinstance(itens_json, str) else itens_json
            if isinstance(itens, dict):
                itens = itens.get("itens", [])
            if not isinstance(itens, list):
                raise ValueError("Itens inválidos")
        except (ValueError, TypeError):
            pendencias.append(f"Nota {nota_id}: itens não puderam ser interpretados")
            continue
        for indice_item, item in enumerate(itens):
            if not isinstance(item, dict):
                continue
            fornecedor = fornecedor_nota
            nome = str(item.get("Produto", item.get("produto", ""))).strip()
            qtd = numero_seguro(item.get("Quantidade", item.get("quantidade")), float('nan'))
            un = _unidade_mov(item.get("Unid", item.get("unid", "")))
            if not nome or not math.isfinite(qtd) or qtd <= 0 or un == "NÃO INFORMADA":
                pendencias.append(f"Nota {nota_id}: {nome or 'produto não identificado'} — quantidade/unidade precisa de revisão")
                continue
            valor_item = numero_seguro(item.get("TotalItem", item.get("total_item", item.get("Total do Item (R$)"))), float("nan"))
            if not math.isfinite(valor_item) or valor_item < 0:
                valor_item = None
            # Conversão apenas entre unidades físicas equivalentes, nunca entre caixas e kg.
            if un == "G": qtd, un = qtd / 1000, "KG"
            if un == "ML": qtd, un = qtd / 1000, "L"
            catalogo = identificar_catalogo_mov(nome)
            desc_ref = catalogo[1] if catalogo else nome
            fator = conversao_catalogo_mov(desc_ref, un)
            # Não presume que toda caixa de molho branco contenha 15 bags:
            # o catálogo eSupri código 760120 especifica 6 x 1,2 kg.
            qtd_convertida = round(qtd * fator[1], 6) if fator else None
            un_convertida = fator[2] if fator else ""
            embalagens = round(qtd * fator[0], 6) if fator else None
            categoria_original = str(item.get("Categoria", item.get("categoria", "Não informada")))
            chave_cat = _chave_produto_mov(categoria_original)
            chave_nome = _chave_produto_mov(nome)
            grupo = ("Horte" if any(x in chave_cat for x in ("HORTE", "HORTIFRUT")) else
                     "Molhos" if "MOLHO " in chave_nome or chave_nome.startswith("MOLHO") else "Outros")
            ajuste = ajustes_mov.get((str(nota_id), indice_item))
            origem = "Fornecedor especializado" if False else "Outras origens"
            if ajuste:
                if ajuste[8] is not None:
                    valor_item = float(ajuste[8])
                nome = ajuste[0] if ajuste[0] is not None else nome
                fornecedor = ajuste[1] if ajuste[1] is not None else fornecedor
                categoria_original = ajuste[2] if ajuste[2] is not None else categoria_original
                qtd = float(ajuste[3]) if ajuste[3] is not None else qtd
                un = ajuste[4] if ajuste[4] is not None else un
                origem = ajuste[5] or "Outras origens"
                grupo = ("Horte" if "HORTE" in _chave_produto_mov(categoria_original) else
                         "Molhos" if "MOLHO" in _chave_produto_mov(nome) else "Outros")
                if ajuste[6] is not None and ajuste[7]:
                    fator = (1, float(ajuste[6]), ajuste[7])
                    qtd_convertida = round(qtd * fator[1], 6)
                    un_convertida = fator[2]
                    embalagens = qtd
                else:
                    fator = conversao_catalogo_mov(desc_ref, un)
                    qtd_convertida = round(qtd * fator[1], 6) if fator else None
                    un_convertida = fator[2] if fator else ""
                    embalagens = round(qtd * fator[0], 6) if fator else None
            registros.append({"Nota": nota_id, "Índice do item": indice_item, "Origem": origem,
                              "Fator conversão": fator[1] if fator else None, "Fornecedor": fornecedor, "Produto": nome.upper(),
                              "Chave": _chave_produto_mov(nome), "Categoria": categoria_original,
                              "Quantidade": qtd, "Unidade": un, "Valor total gasto (R$)": valor_item, "Grupo": grupo,
                              "Código catálogo": catalogo[0] if catalogo else "",
                              "Descrição catálogo": desc_ref if catalogo else "",
                              "Unidades internas": embalagens, "Quantidade convertida": qtd_convertida,
                              "Unidade convertida": un_convertida})
    if not registros:
        st.info("Nenhum item com quantidade e unidade válidas foi encontrado nas notas deste mês.")
    else:
        df_mov = pd.DataFrame(registros)
        # Aplica somente associações confirmadas pelo operador. Preserva os nomes
        # originais para auditoria, pesquisa e eventual reversão das equivalências.
        df_mov["Produto original"] = df_mov["Produto"]
        # Normalização conservadora de descrições equivalentes entre fornecedores.
        # As regras manuais do Supabase têm prioridade sobre estes padrões.
        def _padrao_automatico_horte(nome, categoria):
            """Nome único por produto para a apresentação do Horte, sem editar notas.

            A unidade continua sendo somada separadamente quando não há conversão.
            Evita interpretar nomes de fornecedores e abreviações como produtos novos.
            """
            if not any(x in _chave_produto_mov(categoria) for x in ("HORTE", "HORTIFRUT")):
                return None
            chave = _chave_produto_mov(nome)
            palavras = set(re.findall(r"[A-Z0-9]+", chave))
            if not palavras:
                return None
            # Uma linha por família solicitada no Horte geral. A variedade
            # roxa continua separada, mas crespa e hidropônica são equivalentes
            # para o relatório gerencial conforme orientação do operador.
            if "ALFACE" in palavras:
                if any(p.startswith("ROX") for p in palavras):
                    return "ALFACE ROXA"
                return "ALFACE HIDROPÔNICA"
            # Tomates de fornecedores e variedades comerciais consolidados.
            if "TOMATE" in palavras:
                return "TOMATE"
            # Brócolis fresco agrupado; congelado e processado seguem separados.
            if any(p.startswith("BROCOL") or p.startswith("BROCOLI") for p in palavras):
                if any(p.startswith(("CONG", "FLORETE", "DESIDR", "SECO")) for p in palavras):
                    return None
                return "BRÓCOLIS"
            if "SALSINHA" in palavras or "SALSA" in palavras:
                return "SALSA"
            # Itens processados ou congelados não devem ser misturados com frescos.
            if any(p.startswith(("CONG", "DESIDR", "SECO", "PICAD", "FLORETE")) for p in palavras):
                # Exceção: mesmo alho inteiro descascado congelado, com diferenças
                # apenas na pontuação e espaços da descrição da embalagem.
                if {"ALHO", "INTEIRO", "DESC"}.issubset(palavras) and "CONG" in palavras:
                    return "ALHO INTEIRO DESCASCADO CONGELADO"
                return None
            familias = (
                ("CEBOLINHA", "CEBOLINHA"),
                ("MANJERICAO", "MANJERICÃO"),
                ("JAMBU", "JAMBU"),
                ("CENOURA", "CENOURA"),
                ("BERINJELA", "BERINJELA"),
                ("ABOBRINHA", "ABOBRINHA ITALIANA"),
                ("SALSA", "SALSA"),
                ("COENTRO", "COENTRO"),
            )
            for palavra, padrao in familias:
                if palavra in palavras:
                    return padrao
            if "CEBOLA" in palavras:
                if any(p in palavras for p in ("ROXA", "ROXO")):
                    return "CEBOLA ROXA"
                if any(p in palavras for p in ("BRANCA", "BRANCO")):
                    return "CEBOLA BRANCA"
                return "CEBOLA"
            if "RUCULA" in palavras:
                return "RÚCULA"
            if "ALHO" in palavras and "PORO" in palavras:
                return "ALHO-PORÓ"
            return None

        def _nome_final_mov(linha):
            # A padronização por família tem prioridade na tabela geral.
            # A equivalência manual continua atendendo produtos sem regra de família.
            automatico = _padrao_automatico_horte(linha["Produto original"], linha["Categoria"])
            manual = equivalencias_mov.get(linha["Chave"])
            nome = automatico or manual or linha["Produto original"]
            # Aplica a mesma regra ao nome manual, evitando duas linhas para
            # 'ALFACE HIDROPONICA' e 'ALFACE HIDROPÔNICA'.
            return _padrao_automatico_horte(nome, linha["Categoria"]) or nome

        df_mov["Produto padronizado"] = df_mov.apply(_nome_final_mov, axis=1)
        df_mov["Produto"] = df_mov["Produto padronizado"]
        df_mov["Chave"] = df_mov["Produto"].map(_chave_produto_mov)
        st.caption("Os relatórios são apenas de consulta: não alteram notas, inventário, CMV nem DRE. Descrições equivalentes de hortifruti (alface, cebolinha, manjericão, jambu, cenoura e outros) são agrupadas; suas associações manuais têm prioridade.")
        with st.expander("🔗 Unificar Produtos — cadastrar equivalências", expanded=False):
            st.caption("Escolha descrições de notas que representam exatamente o mesmo produto. "
                       "O agrupamento é válido para todos os meses e fornecedores; KG, UN, CX e MAÇO "
                       "continuam separados. Não una variedades ou embalagens diferentes sem conferir.")
            nomes_originais = sorted(df_mov["Produto original"].dropna().astype(str).unique().tolist())
            opcoes_nome_padrao = sorted(set(nomes_originais) | set(equivalencias_mov.values()))
            nome_escolhido = st.selectbox("Produto principal (nome padronizado)",
                options=["— Digitar novo nome —"] + opcoes_nome_padrao,
                key="mov_produto_principal")
            nome_novo = st.text_input("Novo nome padronizado (se necessário)",
                placeholder="Ex.: ALFACE HIDROPÔNICA", key="mov_nome_padrao_novo")
            variantes = st.multiselect("Descrições que devem ser unificadas",
                options=nomes_originais, key="mov_variantes_unificar")
            if st.button("💾 Salvar equivalências", type="primary", key="mov_salvar_equivalencias"):
                nome_final = (nome_novo if nome_escolhido == "— Digitar novo nome —" else nome_escolhido).strip().upper()
                if not nome_final or not variantes:
                    st.error("Informe o nome padronizado e selecione pelo menos uma descrição.")
                else:
                    try:
                        with conectar_db() as conn, conn.cursor() as cur:
                            for variante in variantes:
                                cur.execute("""INSERT INTO equivalencias_produtos_mov_spoleto
                                    (chave_original, nome_padrao) VALUES (%s,%s)
                                    ON CONFLICT (chave_original) DO UPDATE SET
                                    nome_padrao=EXCLUDED.nome_padrao, atualizado_em=NOW()""",
                                    (_chave_produto_mov(variante), nome_final))
                        st.success("Equivalências salvas para todos os meses.")
                        st.rerun()
                    except Exception as erro_equiv:
                        st.error(f"Erro ao salvar equivalências: {erro_equiv}")
            if equivalencias_mov:
                st.markdown("**Equivalências já cadastradas**")
                st.dataframe(pd.DataFrame([
                    {"Descrição original": k, "Produto padronizado": v}
                    for k, v in sorted(equivalencias_mov.items())]),
                    hide_index=True, use_container_width=True)
                remover_equiv = st.selectbox("Remover equivalência", ["— Selecione —"] + sorted(equivalencias_mov),
                    key="mov_remover_equiv")
                if st.button("🗑️ Remover equivalência selecionada", key="mov_excluir_equiv"):
                    if remover_equiv == "— Selecione —":
                        st.warning("Selecione uma equivalência para remover.")
                    else:
                        try:
                            with conectar_db() as conn, conn.cursor() as cur:
                                cur.execute("DELETE FROM equivalencias_produtos_mov_spoleto WHERE chave_original=%s",
                                            (remover_equiv,))
                            st.success("Equivalência removida.")
                            st.rerun()
                        except Exception as erro_equiv:
                            st.error(f"Erro ao remover equivalência: {erro_equiv}")

        with st.expander("✏️ Editar produtos, fornecedores, quantidades e conversões", expanded=False):
            st.caption("Edite as linhas abaixo e clique em Salvar. Os ajustes são guardados em tabela separada no Supabase; as notas fiscais originais e a DRE não são modificadas. Para alterar a origem, selecione Fornecedor especializado ou Outras origens.")
            colunas_edicao = ["Nota", "Índice do item", "Produto", "Fornecedor", "Categoria", "Quantidade", "Unidade", "Valor total gasto (R$)", "Origem", "Fator conversão", "Unidade convertida"]
            edicao_mov = df_mov[colunas_edicao].copy()
            edicao_mov["Produto"] = df_mov["Produto original"]
            edicao_mov["Fator conversão"] = edicao_mov["Fator conversão"].astype(float)
            tabela_editada = st.data_editor(edicao_mov, hide_index=True, use_container_width=True,
                disabled=["Nota", "Índice do item"], num_rows="fixed", key=f"editor_mov_{mes_ativo}",
                column_config={"Origem": st.column_config.SelectboxColumn("Origem", options=["Fornecedor especializado", "Outras origens"]),
                               "Quantidade": st.column_config.NumberColumn("Quantidade", min_value=0.0),
                               "Valor total gasto (R$)": st.column_config.NumberColumn("Valor total gasto (R$)", min_value=0.0, format="R$ %.2f"),
                               "Fator conversão": st.column_config.NumberColumn("Fator conversão (por unidade)", min_value=0.0)})
            if st.button("💾 Salvar ajustes de movimentação", key=f"salvar_mov_{mes_ativo}", type="primary"):
                try:
                    with conectar_db() as conn:
                        with conn.cursor() as cur:
                            for _, linha in tabela_editada.iterrows():
                                quantidade = float(linha["Quantidade"])
                                if not math.isfinite(quantidade) or quantidade < 0:
                                    raise ValueError("Quantidade inválida: informe um número maior ou igual a zero")
                                valor_editado = linha["Valor total gasto (R$)"]
                                valor_editado = None if pd.isna(valor_editado) else float(valor_editado)
                                if valor_editado is not None and (not math.isfinite(valor_editado) or valor_editado < 0):
                                    raise ValueError("Valor total gasto inválido")
                                fc = linha["Fator conversão"]
                                fc = None if pd.isna(fc) else float(fc)
                                if fc is not None and (not math.isfinite(fc) or fc < 0):
                                    raise ValueError("Fator de conversão inválido")
                                cur.execute("""INSERT INTO ajustes_movimentacao_spoleto
                                  (mes, nota_id, item_indice, produto, fornecedor, categoria, quantidade, unidade,
                                   grupo_origem, fator_conversao, unidade_conversao, valor_total)
                                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                  ON CONFLICT (mes, nota_id, item_indice) DO UPDATE SET
                                  produto=EXCLUDED.produto, fornecedor=EXCLUDED.fornecedor,
                                  categoria=EXCLUDED.categoria, quantidade=EXCLUDED.quantidade,
                                  unidade=EXCLUDED.unidade, grupo_origem=EXCLUDED.grupo_origem,
                                  fator_conversao=EXCLUDED.fator_conversao,
                                  unidade_conversao=EXCLUDED.unidade_conversao,
                                  valor_total=EXCLUDED.valor_total, atualizado_em=NOW()""",
                                  (mes_ativo, str(linha["Nota"]), int(linha["Índice do item"]),
                                   str(linha["Produto"]), str(linha["Fornecedor"]), str(linha["Categoria"]),
                                   quantidade, str(linha["Unidade"]), str(linha["Origem"]), fc,
                                   str(linha["Unidade convertida"]) if pd.notna(linha["Unidade convertida"]) else "", valor_editado))
                    st.success("Ajustes salvos. Atualizando tabelas...")
                    st.rerun()
                except Exception as erro_salvar_mov:
                    st.error(f"Não foi possível salvar: {erro_salvar_mov}")

        categoria_mov = st.selectbox("Categoria das notas", ["Todas"] + sorted(df_mov["Categoria"].unique().tolist()), key="filtro_categoria_mov")
        pesquisa_mov = st.text_input("Pesquisar produto ou código", key="pesquisa_mov")
        if categoria_mov != "Todas":
            df_mov = df_mov[df_mov["Categoria"] == categoria_mov]
        if pesquisa_mov.strip():
            termo = re.escape(pesquisa_mov.strip())
            df_mov = df_mov[df_mov["Produto"].str.contains(termo, case=False, na=False) | df_mov["Produto original"].str.contains(termo, case=False, na=False) | df_mov["Código catálogo"].str.contains(termo, na=False)]
        def tabela_grupo_mov(dados, titulo):
            st.markdown(f"#### {titulo}")
            if dados.empty:
                st.info("Nenhuma entrada encontrada neste grupo no mês selecionado.")
                return
            # UMA linha por produto padronizado, independentemente da descrição
            # do fornecedor. Unidades diferentes não são somadas entre si:
            # aparecem discriminadas na mesma linha.
            linhas = []
            for chave, grupo in dados.groupby("Chave", dropna=False, sort=True):
                unidades = (grupo.assign(Unidade=grupo["Unidade"].fillna("").astype(str).str.strip().str.upper())
                    .groupby("Unidade", dropna=False)["Quantidade"].sum())
                unidade_unica = len(unidades) == 1
                if unidade_unica:
                    quantidade = float(unidades.iloc[0])
                    unidade = str(unidades.index[0])
                else:
                    quantidade = " + ".join(f"{q:,.3f}".replace(",", "X").replace(".", ",").replace("X", ".").rstrip("0").rstrip(",") + f" {u or 'SEM UNIDADE'}" for u, q in unidades.items())
                    unidade = "MISTAS"
                convertidas = grupo[grupo["Unidade convertida"].fillna("").astype(str).str.strip() != ""]
                conv_unidades = convertidas["Unidade convertida"].dropna().astype(str).str.upper().unique().tolist()
                convertido = (float(convertidas["Quantidade convertida"].sum(min_count=1))
                              if len(conv_unidades) == 1 and not convertidas.empty else None)
                linhas.append({
                    "Produto": str(grupo["Produto"].iloc[0]),
                    "Quantidade": round(quantidade, 3) if isinstance(quantidade, (int, float)) else quantidade,
                    "Unidade": unidade,
                    "Valor total gasto (R$)": grupo["Valor total gasto (R$)"].sum(min_count=1),
                    "Convertido": convertido if convertido is not None else "",
                    "Unidade convertida": conv_unidades[0] if len(conv_unidades) == 1 else "",
                    "Notas": grupo["Nota"].nunique(),
                })
            agrupado = pd.DataFrame(linhas).sort_values("Produto")
            st.metric("Total gasto neste grupo", f"R$ {formatar_numero_br(dados['Valor total gasto (R$)'].sum())}")
            if dados["Valor total gasto (R$)"].isna().any():
                st.caption("Alguns itens não têm valor informado: o total exibido é parcial.")
            st.dataframe(agrupado, hide_index=True, use_container_width=True,
                column_config={"Valor total gasto (R$)": st.column_config.NumberColumn("Valor total gasto (R$)", format="R$ %.2f")})
            st.download_button(f"⬇️ Exportar {titulo} (CSV)", agrupado.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                file_name=f"{titulo.lower().replace(' ', '_')}_{mes_ativo}.csv", mime="text/csv", key=f"export_mov_{titulo}")
        st.markdown("### 🥬 Horte — fornecedor especializado e total geral")
        st.caption("Selecione o fornecedor especializado de Horte. O total geral reúne as compras de todos os fornecedores, sem duplicar notas nem alterar a DRE.")
        df_horte = df_mov[df_mov["Grupo"] == "Horte"].copy()
        fornecedores_horte = sorted(df_horte["Fornecedor"].fillna("Não informado").astype(str).unique().tolist())
        fornecedores_especializados = st.multiselect(
            "Fornecedor(es) especializado(s) de Horte",
            options=fornecedores_horte,
            key="fornecedores_especializados_horte_mov",
            help="Escolha pelo nome que aparece nas notas fiscais. O total geral inclui também os demais fornecedores.")
        if not fornecedores_especializados:
            st.info("Selecione acima o fornecedor de Horte para separar suas entradas das compras em supermercados e outras origens.")
        df_especial = df_horte[(df_horte["Fornecedor"].fillna("Não informado").astype(str).isin(fornecedores_especializados)) | (df_horte["Origem"] == "Fornecedor especializado")]
        df_outras = df_horte[~df_horte.index.isin(df_especial.index)]
        tabela_grupo_mov(df_especial, "Horte - Fornecedor especializado")
        tabela_grupo_mov(df_horte, "Horte - Total geral")
        st.caption("Uma linha por produto: quantidades e valores de todos os fornecedores são reunidos. Unidades diferentes ficam discriminadas, sem conversão presumida. As notas originais permanecem intactas.")
        with st.expander("🔎 Conferir notas e fornecedores do Horte"):
            st.dataframe(df_horte.drop(columns=["Chave"]), hide_index=True, use_container_width=True)
        tabela_grupo_mov(df_mov[df_mov["Grupo"] == "Molhos"], "Molhos")
        with st.expander("📋 Todos os produtos (outras categorias)"):
            tabela_grupo_mov(df_mov, "Todos os produtos")
        with st.expander("🔎 Notas de origem, códigos e conversões"):
            st.dataframe(df_mov.drop(columns=["Chave"]), hide_index=True, use_container_width=True)
        st.warning("Atenção: o catálogo eSupri descreve o molho branco código 760120 como caixa com 6 bags de 1,2 kg, diferente dos 15 bags informados. "
                   "Somente descrições/códigos identificados com segurança recebem conversão automática. "
                   "Embalagens divergentes devem ser conferidas na nota antes de converter.")
    if pendencias:
        with st.expander(f"⚠️ {len(pendencias)} itens/notas exigem revisão"):
            st.warning("Itens sem quantidade ou unidade confiável não entram na soma. Revise a nota de origem.")
            st.write("\n".join(f"- {x}" for x in pendencias[:200]))
    st.info("Consumo real por produto exige estoque inicial e final na mesma unidade e identificação exata do produto. "
            "O inventário atual guarda contagens por produto cadastrado, mas as notas podem usar nomes e embalagens diferentes. "
            "Por segurança, esta versão não apresenta compras como se fossem consumo.")

elif menu == "📦 Inventário e Produtos":
    st.subheader(f"📦 Inventário e Produtos — {NOMES_MESES[mes_ativo]}")
    interface_cadastro_produto()
    interface_excluir_produto()
    interface_classificar_estoque()
    interface_editar_precos()
    # Saldo inicial único: inclui Alimentos, Horte, Bebidas e Descartáveis.
    with st.expander("💰 Estoque inicial do mês — valor total", expanded=False):
        st.caption("Informe apenas o valor total do inventário anterior (Alimentos + Horte + Bebidas + Descartáveis). "
                   "Se informado, prevalece sobre o inventário anterior fechado.")
        saldos = consultar_saldos_iniciais(mes_ativo)
        inv_estado = inventario_do_mes(mes_ativo)
        bloqueado = bool(inv_estado and inv_estado[1] == 'FECHADO')
        if bloqueado:
            st.warning("Inventário fechado: reabra para editar o estoque inicial.")
        with st.form(f"form_saldo_inicial_{mes_ativo}"):
            campo = st.text_input("Estoque inicial total (R$)",
                value=formatar_numero_br(saldos['Total']) if 'Total' in saldos else "",
                placeholder="Ex.: 8.000,00", disabled=bloqueado)
            if st.form_submit_button("💾 Salvar estoque inicial total", disabled=bloqueado):
                try:
                    if not campo.strip() or not re.fullmatch(r"[0-9., ]+", campo.strip()):
                        raise ValueError("Informe um valor em reais, por exemplo 8.000,00.")
                    salvar_saldos_iniciais(mes_ativo, converter_numero_br(campo))
                    st.success("Estoque inicial total salvo no Supabase!")
                    st.rerun()
                except Exception as erro:
                    st.error(f"Não foi possível salvar: {erro}")
        if 'Total' in saldos:
            st.info("Saldo inicial total registrado. Será utilizado após o fechamento do inventário.")
    if "resultado_importacao_estoque" in st.session_state:
        st.success(st.session_state.pop("resultado_importacao_estoque"))
    produtos = listar_produtos_estoque()
    if not produtos:
        with st.expander("📥 Importar produtos da planilha Excel", expanded=True):
            arquivo = st.file_uploader("Planilha de inventário (colunas A: nome, B: unidade, C: preço)", type=["xlsx"], key="importar_estoque")
            if arquivo and st.button("Importar produtos para o Supabase"):
                try:
                    qtd, repetidos = importar_planilha_estoque(arquivo)
                    st.session_state.resultado_importacao_estoque = f"{qtd} produtos importados; {repetidos} já cadastrados foram mantidos."
                    st.rerun()
                except Exception as erro:
                    st.error(f"Erro na importação: {erro}")
    else:
        with st.expander("📥 Importar mais produtos da planilha"):
            arquivo = st.file_uploader("Planilha Excel", type=["xlsx"], key="importar_estoque_adicional")
            if arquivo and st.button("Importar itens que ainda não existem"):
                try:
                    qtd, repetidos = importar_planilha_estoque(arquivo)
                    st.session_state.resultado_importacao_estoque = f"{qtd} novos produtos; {repetidos} já cadastrados."
                    st.rerun()
                except Exception as erro:
                    st.error(f"Erro na importação: {erro}")
    produtos = listar_produtos_estoque()
    contagem = quantidades_do_mes(mes_ativo)
    linhas = []
    for pid, codigo, nome, cat, unid, preco in produtos:
        qtd = contagem.get(pid)
        preco = float(preco or 0)
        linhas.append({"Produto": nome, "Unidade": unid, "Categoria": cat,
                       "Preço unitário": preco, "Quantidade": qtd,
                       "Valor em estoque": round(qtd * preco, 2) if qtd is not None else None})
    df_inv = pd.DataFrame(linhas)
    if df_inv.empty:
        st.info("Cadastre ou importe produtos para começar.")
    else:
        st.metric("Valor dos itens contados", f"R$ {formatar_numero_br(df_inv['Valor em estoque'].sum())}")
        st.dataframe(df_inv, use_container_width=True, hide_index=True)
        st.download_button("📥 Baixar inventário em CSV", df_inv.to_csv(index=False, sep=';', decimal=',').encode('utf-8-sig'),
                           file_name=f"inventario_{mes_ativo}.csv", mime='text/csv')
    inv = inventario_do_mes(mes_ativo)
    if inv and inv[1] == 'FECHADO':
        st.success("🔒 Inventário fechado")
        cmv_fechado, aviso_fechado = apurar_cmv_automatico(mes_ativo)
        if aviso_fechado:
            st.warning("CMV ainda pendente: " + aviso_fechado)
        else:
            st.write("**CMV automático da DRE:**")
            st.dataframe(pd.DataFrame([{"Indicador": k, "Valor (R$)": v}
                                      for k, v in cmv_fechado.items()]), hide_index=True, use_container_width=True)
        with st.expander("Reabrir inventário (responsável)"):
            if st.checkbox("Confirmo que quero permitir novas alterações", key=f"confirmar_reabrir_{mes_ativo}"):
                if st.button("Reabrir inventário"):
                    fechar_ou_reabrir(mes_ativo, False)
                    st.rerun()
    elif inv:
        st.info("Inventário aberto. Confira as quantidades antes de fechar.")
        try:
            pendentes = produtos_sem_contagem(mes_ativo)
        except Exception as erro:
            st.error(f"Não foi possível verificar as contagens pendentes: {erro}")
            pendentes = None
        if pendentes:
            st.warning(f"Há {len(pendentes)} produtos sem quantidade. Você pode confirmar que todos esses itens estão zerados.")
            with st.expander(f"Ver os {len(pendentes)} produtos sem contagem"):
                st.dataframe(pd.DataFrame([{"Produto": nome} for _, nome in pendentes]),
                             hide_index=True, use_container_width=True)
        st.caption("Antes de fechar, salve as alterações pendentes na tela de Contagem de Estoque.")
        confirmar = st.checkbox(
            "Revisei o inventário e confirmo que TODOS os produtos sem quantidade estão com estoque zero",
            key=f"confirmar_zeros_{mes_ativo}")
        if st.button("🔒 Confirmar zeros e fechar inventário", disabled=(pendentes is None or not confirmar)):
            try:
                fechar_com_zeros_confirmados(mes_ativo)
            except ValueError as erro:
                st.error(f"Não foi possível fechar o inventário: {erro}")
            except Exception:
                st.error("Não foi possível fechar o inventário. Consulte os logs do Streamlit.")
            else:
                st.success("Inventário fechado. Campos sem quantidade foram registrados como zero.")
                st.rerun()
